"""Persistent, service-wide limits at the Google HTTP call boundary."""
from contextlib import contextmanager
import os

from stayorswitch.network import NetworkError


class ProviderQuotaExceeded(Exception):
    pass


class GoogleUsage:
    def __init__(self, store, clock):
        self.store = store
        self.clock = clock
        self.limits = {
            "autocomplete": int(os.environ.get("STAYORSWITCH_AUTOCOMPLETE_DAILY_CAP", "200")),
            "details": int(os.environ.get("STAYORSWITCH_DETAILS_DAILY_CAP", "50")),
            "routes": int(os.environ.get("STAYORSWITCH_ROUTES_DAILY_CAP", "30")),
        }
        if min(self.limits.values()) < 0:
            raise ValueError("Google request limits must be zero or positive.")

    @contextmanager
    def attempt(self, operation):
        now = self.clock()
        with self.store.lock, self.store.db:
            result = self.store.db.execute("""
                INSERT INTO google_usage (operation, attempted_at, outcome)
                SELECT ?, ?, 'pending' WHERE (
                    SELECT count(*) FROM google_usage WHERE operation=? AND attempted_at>?
                ) < ?
            """, (operation, now, operation, now - 86400, self.limits[operation]))
            if not result.rowcount:
                raise ProviderQuotaExceeded()
            identifier = result.lastrowid
        outcome = "interrupted"
        try:
            yield
            outcome = "success"
        except NetworkError as error:
            outcome = f"http_{error.status_code}" if error.status_code else "network_error"
            raise
        finally:
            with self.store.lock, self.store.db:
                self.store.db.execute("UPDATE google_usage SET outcome=? WHERE id=?",
                                      (outcome, identifier))
