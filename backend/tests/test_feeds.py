"""Refresh an MTA cache containing already fetched service alerts."""
from unittest import TestCase
from unittest.mock import patch

from backend.feeds import LiveEvidence


class FeedCacheTests(TestCase):
    def test_iso_alert_timestamps_survive_refresh(self):
        live = LiveEvidence()
        live.static = {}
        live.static_loaded_at = 20
        earlier = {"feed_id": "subway-alerts", "kind": "alerts", "fetched_at": "2026-12-03T16:00:00Z"}
        latest = dict(earlier, fetched_at="2026-12-03T16:00:10Z")
        self.addCleanup(live.close)
        live.snapshots = {"subway-alerts": [earlier]}
        with (patch("backend.feeds.time.monotonic", return_value=25),
              patch("backend.feeds.time.time", return_value=1796313610),
              patch("backend.feeds.route_ids", return_value=[]),
              patch("backend.feeds.mta.collect_feed", return_value=latest)):
            _, snapshots = live.evidence({})
        self.assertEqual([earlier, latest], snapshots)
