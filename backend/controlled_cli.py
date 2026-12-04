"""Mac-local operator command for one enrolled synthetic recommendation."""
import argparse
import fcntl
import json
import logging
import os
from pathlib import Path
import time

from fastapi import HTTPException

from .apns import ControlledAPNs, Outcome
from .controlled_notifications import Controlled, read_cipher
from .store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--topic", default="com.stayorswitch.app")
    parser.add_argument("--environment", choices=("development", "production"), default="development")
    parser.add_argument("--live", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("arm").add_argument("installation")
    commands.add_parser("disarm")
    send = commands.add_parser("send")
    send.add_argument("session")
    send.add_argument("key_idempotency")
    send.add_argument("--simulator-payload", action="store_true")
    options = parser.parse_args()
    if not options.db.is_file():
        parser.error("Use an existing pilot or rehearsal database")
    if options.live and (os.getenv("STAYORSWITCH_CONTROLLED_REAL") != "true"
                         or options.environment != "development" or getattr(options, "simulator_payload", False)):
        parser.error("Live sends require explicit sandbox configuration")
    lock_file = options.db.with_suffix(".controlled.lock")
    fd = os.open(lock_file, os.O_WRONLY | os.O_CREAT, 0o600)
    with os.fdopen(fd, "w") as lock:
        if options.command == "send":
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        store = Store(options.db, recover_legacy_push=False)
        try:
            service = Controlled(store, read_cipher(options.key), topic=options.topic,
                                 environment=options.environment, fake=not options.live)
            if options.command in ("arm", "disarm"):
                service.arm(options.installation) if options.command == "arm" else service.disarm()
                print("armed" if options.command == "arm" else "disarmed")
                return
            service.recover()
            rid = service.enqueue(options.session, options.key_idempotency)
            sender = lambda token, payload: Outcome("accepted", "FAKE_ACCEPTED")
            if options.live:
                logging.getLogger("httpx").setLevel(logging.WARNING)
                with Path(os.environ["APNS_KEY_PATH"]).open() as key:
                    if os.fstat(key.fileno()).st_mode & 0o077:
                        parser.error("APNs key requires mode 0600 or stricter")
                    sender = ControlledAPNs(team=os.environ["APNS_TEAM_ID"], key_id=os.environ["APNS_KEY_ID"],
                                            key=key.read(), topic=options.topic, environment=options.environment)
            try:
                while service.dispatch(rid, sender) == "retry":
                    with store.lock:
                        row = service.row(store.db, "SELECT retry_at FROM controlled_outbox WHERE id=?", rid)
                    time.sleep(max(0, min(2, row["retry_at"] - time.time())))
            finally:
                if options.live:
                    sender.close()
            with store.lock:
                row = service.row(store.db, "SELECT * FROM controlled_outbox WHERE id=?", rid)
            print(json.dumps(service.payload(row) if options.simulator_payload and row["status"] == "accepted"
                             else {"recommendation": rid, "status": row["status"], "reason": row["reason"]}))
        except HTTPException as error:
            parser.exit(2, f"{error.detail}\n")
        finally:
            store.close()


if __name__ == "__main__":
    main()
