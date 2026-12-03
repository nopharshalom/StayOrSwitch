"""Request ceilings count separate Google operations across backend restarts."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.store import Store
from backend.usage import GoogleUsage, ProviderQuotaExceeded
from stayorswitch.network import NetworkError


class GoogleUsageTests(unittest.TestCase):
    def test_limits_failed_attempts_and_restart(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {
            "STAYORSWITCH_AUTOCOMPLETE_DAILY_CAP": "1",
            "STAYORSWITCH_DETAILS_DAILY_CAP": "1",
            "STAYORSWITCH_ROUTES_DAILY_CAP": "0",
        }):
            path = Path(folder) / "trips.sqlite3"
            now = [100_000]
            store = Store(path)
            usage = GoogleUsage(store, lambda: now[0])
            with self.assertRaises(NetworkError), usage.attempt("autocomplete"):
                raise NetworkError("FORBIDDEN", "Forbidden", 403)
            store.close()
            store = Store(path)
            try:
                usage = GoogleUsage(store, lambda: now[0])
                with self.assertRaises(ProviderQuotaExceeded), usage.attempt("autocomplete"):
                    self.fail("Failed attempts must count toward the ceiling.")
                with self.assertRaises(ProviderQuotaExceeded), usage.attempt("routes"):
                    self.fail("Zero must disable Google Routes.")
                with usage.attempt("details"):
                    pass
                now[0] += 86401
                with usage.attempt("autocomplete"):
                    pass
                self.assertEqual([("autocomplete", "http_403"), ("details", "success"),
                                  ("autocomplete", "success")],
                                 store.db.execute("SELECT operation, outcome FROM google_usage ORDER BY id").fetchall())
            finally:
                store.close()
