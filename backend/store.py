"""Small transactional session store for a single-host service."""
import json
from pathlib import Path
import sqlite3
from threading import RLock


class Store:
    def __init__(self, path, *, recover_legacy_push=True):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = RLock()
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS trips (id TEXT PRIMARY KEY, owner TEXT, body TEXT NOT NULL)")
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS push_outbox (
                trip_id TEXT NOT NULL, family TEXT NOT NULL, recommendation_id TEXT NOT NULL,
                expires REAL NOT NULL, status TEXT NOT NULL, PRIMARY KEY (trip_id, family)
            )
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS trip_creations (
                owner TEXT NOT NULL, request_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
                trip_id TEXT NOT NULL, PRIMARY KEY(owner, request_key)
            )
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS google_usage (
                id INTEGER PRIMARY KEY, operation TEXT NOT NULL, attempted_at REAL NOT NULL,
                outcome TEXT NOT NULL
            )
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS shadow_traces (
                id INTEGER PRIMARY KEY, trip_id TEXT NOT NULL, cutoff REAL NOT NULL,
                body TEXT NOT NULL
            )
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS trip_observations (
                trip_id TEXT NOT NULL, event_id TEXT NOT NULL, route_version INTEGER NOT NULL,
                observed_at REAL NOT NULL, received_at REAL NOT NULL, source TEXT NOT NULL,
                payload_hash TEXT NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY (trip_id, event_id)
            )
        """)
        self.db.execute("CREATE INDEX IF NOT EXISTS shadow_traces_trip ON shadow_traces(trip_id, id)")
        self.db.execute("CREATE INDEX IF NOT EXISTS google_usage_period ON google_usage(operation, attempted_at)")
        self.db.execute("CREATE INDEX IF NOT EXISTS trip_observations_order ON trip_observations(trip_id, observed_at, event_id)")
        if recover_legacy_push:
            self.db.execute("UPDATE push_outbox SET status='ABANDONED' WHERE status='PENDING'")
        self.db.commit()

    def get(self, identifier, owner):
        row = self.db.execute("SELECT body FROM trips WHERE id=? AND owner=?", (identifier, owner)).fetchone()
        return json.loads(row[0]) if row else None

    def _write(self, trip):
        # Provider routes, addresses and rendered instructions are transient.
        persisted = {key: trip[key] for key in (
            "id", "owner", "version", "reference_id", "expires", "state",
            "state_expires", "action", "receipts", "suppressed", "last_sent"
        )}
        persisted["preview"] = trip.get("preview", False)
        persisted["shadow_only"] = trip.get("shadow_only", False)
        for key in ("continuous", "revision", "observed_at", "observation_id", "platform", "platforms", "watch_lines",
                    "destination_id", "selected_pattern", "directional_segments", "evidence_expires", "monitor_reason",
                    "last_trace_key", "monitoring_consent", "tracker_checkpoint", "inferred_state", "physical_state",
                    "permission_revoked", "confirmation_dismissed", "last_received_at", "created_at"):
            if key in trip:
                persisted[key] = trip[key]
        self.db.execute("INSERT OR REPLACE INTO trips VALUES (?, ?, ?)",
                        (trip["id"], trip["owner"], json.dumps(persisted)))

    def save(self, trip, reservation=None):
        with self.db:
            if reservation is not None:
                self.db.execute("INSERT INTO push_outbox VALUES (?, ?, ?, ?, 'PENDING')", reservation)
            self._write(trip)

    def restore(self, now):
        rows = self.db.execute("""
            SELECT body FROM trips WHERE json_extract(body, '$.continuous') = 1
              AND json_extract(body, '$.expires') > ?
              AND json_extract(body, '$.state') NOT IN ('STOPPED', 'COMPLETED', 'EXPIRED')
        """, (now,))
        return [json.loads(row[0]) for row in rows]

    def save_shadow(self, trip, cutoff, trace=None):
        with self.db:
            self._write(trip)
            if trace is not None:
                self.db.execute("INSERT INTO shadow_traces(trip_id, cutoff, body) VALUES (?, ?, ?)",
                                (trip["id"], cutoff, json.dumps(trace)))

    def creation_receipt(self, owner, key):
        return self.db.execute(
            "SELECT fingerprint, trip_id FROM trip_creations WHERE owner=? AND request_key=?",
            (owner, key),
        ).fetchone()

    def create_trip(self, trip, key, fingerprint, now, *, retire_controlled=None):
        with self.db:
            superseded = self.db.execute("""
                SELECT id FROM trips
                WHERE owner=? AND coalesce(json_extract(body,'$.preview'),0)=?
                    AND json_extract(body,'$.state') NOT IN ('STOPPED','EXPIRED','COMPLETED')
            """, (trip["owner"], trip["preview"])).fetchall()
            self.db.execute("""
                UPDATE trips SET body=json_remove(json_set(body,'$.state','STOPPED','$.expires',?), '$.tracker_checkpoint', '$.inferred_state')
                WHERE owner=? AND coalesce(json_extract(body,'$.preview'),0)=?
                    AND json_extract(body,'$.state') NOT IN ('STOPPED','EXPIRED','COMPLETED')
            """, (now, trip["owner"], trip["preview"]))
            for (old_id,) in superseded:
                self.db.execute("DELETE FROM trip_observations WHERE trip_id=?", (old_id,))
            if retire_controlled is not None:
                retire_controlled(self.db, trip["owner"])
            self._write(trip)
            if key:
                self.db.execute("INSERT INTO trip_creations VALUES (?,?,?,?)",
                                (trip["owner"], key, fingerprint, trip["id"]))

    def observation_hash(self, trip_id, event_id):
        row = self.db.execute(
            "SELECT payload_hash FROM trip_observations WHERE trip_id=? AND event_id=?",
            (trip_id, event_id),
        ).fetchone()
        return row[0] if row else None

    def record_observations(self, trip, entries, *, purge_existing=False):
        with self.db:
            if purge_existing:
                self.db.execute("DELETE FROM trip_observations WHERE trip_id=?", (trip["id"],))
            for item in entries:
                self.db.execute(
                    "INSERT INTO trip_observations VALUES (?,?,?,?,?,?,?,?)",
                    (trip["id"], item["event_id"], item["route_version"], item["observed_at"],
                     item["received_at"], item["source"], item["payload_hash"], json.dumps(item["body"])),
                )
            self._write(trip)

    def load_observations(self, trip_id):
        rows = self.db.execute(
            "SELECT body FROM trip_observations WHERE trip_id=? ORDER BY observed_at, event_id",
            (trip_id,),
        ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def save_ended(self, trip):
        # Logical deletion in SQLite; WAL pages can persist until checkpointed.
        with self.db:
            self._write(trip)
            self.db.execute("DELETE FROM trip_observations WHERE trip_id=?", (trip["id"],))

    def finish_push(self, trip_id, family, status):
        with self.db:
            self.db.execute("UPDATE push_outbox SET status=? WHERE trip_id=? AND family=?",
                            (status, trip_id, family))

    def purge(self, now):
        with self.db:
            self.db.execute("DELETE FROM shadow_traces WHERE cutoff < ?", (now - 604800,))
            self.db.execute("DELETE FROM push_outbox WHERE expires < ?", (now - 86400,))
            self.db.execute("DELETE FROM trip_observations WHERE received_at < ? OR trip_id IN (SELECT id FROM trips WHERE json_extract(body, '$.expires') <= ?)", (now - 86400, now))
            self.db.execute("DELETE FROM trips WHERE json_extract(body, '$.expires') < ?", (now - 86400,))

            self.db.execute("DELETE FROM trip_creations WHERE trip_id NOT IN (SELECT id FROM trips)")

    def close(self):
        with self.lock:
            self.db.close()
