"""Operator-initiated synthetic pushes. No planner or monitoring callbacks."""
from contextlib import contextmanager
import hashlib
import hmac
import os
import re

import time
from pathlib import Path
from typing import Literal
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

CATEGORY = "SOS_CONTROLLED_DECISION_V1"
FIXTURE = "times-square-v1"
DESTINATION = "Times Square–42 St, Manhattan, NY"
TRANSFER = "Queensboro Plaza subway station, Queens, NY"
DISPLAY = dict(currentLine="N", alternativeLine="7", station="Queensboro Plaza",
               direction="Toward Manhattan · 34 St–Hudson Yards",
               reason="Simulated signal delay for a transport test", stayMinutes=27,
               switchMinutes=16, destination=DESTINATION)
ID_PATTERN = r"^[a-f0-9]{32}$"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Registration(Input):
    installation: str = Field(pattern=ID_PATTERN)
    token: str | None = Field(default=None, pattern=r"^(?:[0-9a-fA-F]{2}){16,128}$")
    environment: Literal["development", "production"]
    topic: str = Field(max_length=200, pattern=r"^[a-zA-Z0-9.\-]+$")


class SessionInput(Input):
    installation: str = Field(pattern=ID_PATTERN)
    fixture: Literal["times-square-v1"]
    key: str = Field(pattern=ID_PATTERN)


class Choice(Input):
    action: Literal["STAY", "SWITCH"]
    key: str = Field(pattern=ID_PATTERN)
    version: Literal[1]
    destination: Literal["times-square-v1"]


class SessionView(BaseModel):
    id: str
    fixture: Literal["times-square-v1"]
    version: Literal[1]
    expires: int


class RecommendationView(BaseModel):
    payload_version: Literal[1] = Field(alias="schema")
    kind: Literal["controlled_test"]
    sessionId: str
    recommendationId: str
    version: Literal[1]
    destinationRef: Literal["times-square-v1"]
    deadline: int
    currentLine: str
    alternativeLine: str
    station: str
    direction: str
    reason: str
    stayMinutes: int
    switchMinutes: int
    destination: str
    action: Literal["STAY", "SWITCH"] | None = None
    origin: str | None = None
    mode: Literal["transit"] | None = None
    launchUntil: int | None = None


def read_cipher(path):
    with Path(path).open("rb") as key:
        if os.fstat(key.fileno()).st_mode & 0o077:
            raise ValueError("Controlled token key requires mode 0600 or stricter")
        return Fernet(key.read().strip())


class Controlled:
    def __init__(self, store, cipher, *, environment="development", topic="com.stayorswitch.app",
                 fake=True, clock=time.time, migrate=True):
        self.store, self.cipher, self.clock = store, cipher, clock
        self.environment, self.topic, self.fake = environment, topic, fake
        if migrate:
            with store.lock:
                store.db.executescript("""
                    CREATE TABLE IF NOT EXISTS controlled_devices (
                        installation TEXT PRIMARY KEY, owner TEXT NOT NULL, secret TEXT NOT NULL,
                        token BLOB, generation INTEGER NOT NULL, updated REAL NOT NULL,
                        environment TEXT NOT NULL, topic TEXT NOT NULL, fake INTEGER NOT NULL);
                    CREATE TABLE IF NOT EXISTS controlled_windows (
                        id INTEGER PRIMARY KEY AUTOINCREMENT, installation TEXT NOT NULL, expires REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS controlled_sessions (
                        id TEXT PRIMARY KEY, installation TEXT NOT NULL, owner TEXT NOT NULL,
                        generation INTEGER NOT NULL, expires INTEGER NOT NULL, stopped INTEGER NOT NULL DEFAULT 0,
                        request_key TEXT NOT NULL, UNIQUE(installation, request_key));
                    CREATE TABLE IF NOT EXISTS controlled_outbox (
                        id TEXT PRIMARY KEY, session TEXT NOT NULL UNIQUE, window INTEGER NOT NULL,
                        enqueue_key TEXT NOT NULL UNIQUE, deadline INTEGER NOT NULL, status TEXT NOT NULL,
                        attempts INTEGER NOT NULL DEFAULT 0, attempted_at REAL, retry_at REAL NOT NULL DEFAULT 0,
                        reason TEXT, action TEXT, action_key TEXT, decided_at REAL);
                """)

    @contextmanager
    def transaction(self):
        with self.store.lock, self.store.db:
            db = self.store.db
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def row(db, sql, *args):
        cursor = db.execute(sql, args)
        item = cursor.fetchone()
        return dict(zip((column[0] for column in cursor.description), item)) if item else None

    def device(self, db, installation):
        return self.row(db, "SELECT * FROM controlled_devices WHERE installation=?", installation)

    @staticmethod
    def bind(device, owner, secret):
        if (not secret or not re.fullmatch(r"[a-f0-9]{64}", secret) or device["owner"] != owner
                or not hmac.compare_digest(device["secret"], hashlib.sha256(secret.encode()).hexdigest())):
            raise HTTPException(403, "INSTALLATION_CREDENTIAL_REQUIRED")

    def register(self, owner, secret, body):
        if not secret or not re.fullmatch(r"[a-f0-9]{64}", secret):
            raise HTTPException(403, "INSTALLATION_CREDENTIAL_REQUIRED")
        if (body.environment, body.topic) != (self.environment, self.topic) or (body.token is None) != self.fake:
            raise HTTPException(422, "REGISTRATION_CONFIGURATION_MISMATCH")
        token = (body.token or body.installation).lower().encode()
        with self.transaction() as db:
            existing = self.device(db, body.installation)
            generation = 1
            if existing:
                self.bind(existing, owner, secret)
                generation = existing["generation"] + 1
                if existing["token"] and (existing["environment"], existing["topic"], existing["fake"]) == (
                        self.environment, self.topic, self.fake):
                    try:
                        unchanged = hmac.compare_digest(self.cipher.decrypt(existing["token"]), token)
                    except InvalidToken:
                        raise HTTPException(503, "DEVICE_KEY_UNAVAILABLE") from None
                    if unchanged:
                        db.execute("UPDATE controlled_devices SET updated=? WHERE installation=?",
                                   (self.clock(), body.installation))
                        return existing["generation"]
                self.cancel(db, body.installation)
            db.execute("INSERT OR REPLACE INTO controlled_devices VALUES (?,?,?,?,?,?,?,?,?)",
                       (body.installation, owner, hashlib.sha256(secret.encode()).hexdigest(),
                        self.cipher.encrypt(token), generation, self.clock(), self.environment, self.topic, self.fake))
        return generation

    def cancel(self, db, installation):
        db.execute("UPDATE controlled_sessions SET stopped=1 WHERE installation=?", (installation,))
        db.execute("""UPDATE controlled_outbox SET status='cancelled' WHERE status IN ('queued','retry')
                   AND session IN (SELECT id FROM controlled_sessions WHERE installation=?)""", (installation,))

    def revoke(self, owner, secret, installation):
        with self.transaction() as db:
            device = self.device(db, installation)
            if device:
                self.bind(device, owner, secret)
                self.cancel(db, installation)
                db.execute("UPDATE controlled_devices SET token=NULL,generation=generation+1 WHERE installation=?",
                           (installation,))

    def genuine_active(self, db, owner):
        return db.execute("""SELECT 1 FROM trips WHERE owner=? AND json_extract(body,'$.expires')>?
            AND coalesce(json_extract(body,'$.preview'),0)=0
            AND json_extract(body,'$.state') NOT IN ('STOPPED','EXPIRED','COMPLETED') LIMIT 1""",
                          (owner, self.clock())).fetchone() is not None

    def retire_for_genuine(self, db, owner):
        for (installation,) in db.execute("SELECT installation FROM controlled_devices WHERE owner=?", (owner,)).fetchall():
            self.cancel(db, installation)

    def enroll(self, owner, secret, body):
        with self.transaction() as db:
            device = self.device(db, body.installation)
            if not device or not device["token"]:
                raise HTTPException(409, "DEVICE_NOT_REGISTERED")
            self.bind(device, owner, secret)
            if self.genuine_active(db, owner):
                raise HTTPException(409, "GENUINE_TRIP_ACTIVE")
            session = self.row(db, "SELECT * FROM controlled_sessions WHERE installation=? AND request_key=?",
                               body.installation, body.key)
            if session:
                if session["stopped"] or session["expires"] <= self.clock():
                    raise HTTPException(410, "SESSION_ENDED")
                return SessionView(id=session["id"], expires=session["expires"], fixture=FIXTURE, version=1)
            self.cancel(db, body.installation)
            sid, expires = uuid4().hex, int(self.clock()) + 600
            db.execute("INSERT INTO controlled_sessions VALUES (?,?,?,?,?,0,?)",
                       (sid, body.installation, owner, device["generation"], expires, body.key))
            return SessionView(id=sid, expires=expires, fixture=FIXTURE, version=1)

    def session(self, db, sid):
        return self.row(db, "SELECT * FROM controlled_sessions WHERE id=?", sid)

    def owned_session(self, db, owner, secret, sid):
        session = self.session(db, sid)
        if not session or session["owner"] != owner:
            raise HTTPException(404, "CONTROLLED_SESSION_NOT_FOUND")
        device = self.device(db, session["installation"])
        if not device:
            raise HTTPException(410, "DEVICE_REVOKED")
        self.bind(device, owner, secret)
        return session

    def stop(self, owner, secret, sid):
        with self.transaction() as db:
            self.owned_session(db, owner, secret, sid)
            db.execute("UPDATE controlled_sessions SET stopped=1 WHERE id=?", (sid,))
            db.execute("UPDATE controlled_outbox SET status='cancelled' WHERE session=? AND status IN ('queued','retry')",
                       (sid,))

    def arm(self, installation):
        with self.transaction() as db:
            device = self.device(db, installation)
            if not device or not device["token"]:
                raise HTTPException(409, "DEVICE_NOT_REGISTERED")
            if (device["environment"], device["topic"], device["fake"]) != (self.environment, self.topic, self.fake):
                raise HTTPException(409, "REGISTRATION_CONFIGURATION_MISMATCH")
            enrolled = self.row(db, """SELECT id FROM controlled_sessions WHERE installation=? AND generation=?
                                AND stopped=0 AND expires>? LIMIT 1""",
                                installation, device["generation"], self.clock())
            if not enrolled or self.genuine_active(db, device["owner"]):
                raise HTTPException(409, "CONTROLLED_SESSION_REQUIRED")
            db.execute("UPDATE controlled_windows SET expires=0 WHERE expires>0")
            db.execute("UPDATE controlled_outbox SET status='cancelled' WHERE status IN ('queued','retry')")
            db.execute("INSERT INTO controlled_windows(installation,expires) VALUES (?,?)",
                       (installation, self.clock() + 600))

    def disarm(self):
        with self.transaction() as db:
            db.execute("UPDATE controlled_windows SET expires=0 WHERE expires>0")
            db.execute("UPDATE controlled_outbox SET status='cancelled' WHERE status IN ('queued','retry')")

    def check(self, db, session, window, deadline):
        now = self.clock()
        device = self.device(db, session["installation"]) if session else None
        if (not session or session["stopped"] or not window or not device or not device["token"]
                or (device["environment"], device["topic"], device["fake"]) != (
                    self.environment, self.topic, self.fake)
                or window["installation"] != session["installation"]
                or device["generation"] != session["generation"]
                or now >= min(deadline, session["expires"], window["expires"])
                or self.genuine_active(db, session["owner"])):
            raise HTTPException(410, "CONTROLLED_AUTHORIZATION_ENDED")
        return device

    def enqueue(self, sid, key):
        with self.transaction() as db:
            prior = self.row(db, "SELECT * FROM controlled_outbox WHERE enqueue_key=?", key)
            if prior:
                if prior["session"] != sid:
                    raise HTTPException(409, "ENQUEUE_KEY_CONFLICT")
                return prior["id"]
            session = self.session(db, sid)
            window = self.row(db, "SELECT * FROM controlled_windows WHERE expires>? ORDER BY id DESC LIMIT 1",
                              self.clock())
            deadline = int(min(self.clock() + 120, session["expires"], window["expires"])) if session and window else 0
            self.check(db, session, window, deadline)
            if self.row(db, "SELECT id FROM controlled_outbox WHERE session=?", sid):
                raise HTTPException(409, "SESSION_ALREADY_SENT")
            rid = str(uuid4())
            db.execute("""INSERT INTO controlled_outbox(id,session,window,enqueue_key,deadline,status)
                          VALUES (?,?,?,?,?,'queued')""", (rid, sid, window["id"], key, deadline))
            return rid

    def payload(self, row):
        return dict(aps=dict(category=CATEGORY, alert=dict(title="StayOrSwitch test",
                                                          body="Synthetic transport test")),
                    schema=1, kind="controlled_test", sessionId=row["session"], recommendationId=row["id"],
                    version=1, destinationRef=FIXTURE, deadline=row["deadline"], **DISPLAY)

    def recover(self):
        # Called only under the operator process lock. The API never drains this outbox.
        with self.transaction() as db:
            db.execute("UPDATE controlled_outbox SET status='unconfirmed',reason='INTERRUPTED_SEND' WHERE status='sending'")

    def dispatch(self, rid, sender):
        with self.transaction() as db:
            row = self.row(db, "SELECT * FROM controlled_outbox WHERE id=?", rid)
            if not row or row["status"] not in ("queued", "retry") or row["retry_at"] > self.clock():
                return row["status"] if row else "missing"
            session = self.session(db, row["session"])
            window = self.row(db, "SELECT * FROM controlled_windows WHERE id=?", row["window"])
            try:
                device = self.check(db, session, window, row["deadline"])
                if (device["environment"], device["topic"], device["fake"]) != (
                        self.environment, self.topic, self.fake):
                    raise HTTPException(410, "TRANSPORT_CONFIGURATION_MISMATCH")
                token = self.cipher.decrypt(device["token"]).decode()
            except (HTTPException, InvalidToken):
                db.execute("UPDATE controlled_outbox SET status='cancelled',reason='AUTHORIZATION_OR_KEY' WHERE id=?", (rid,))
                return "cancelled"
            db.execute("UPDATE controlled_outbox SET status='sending',attempts=attempts+1,attempted_at=? WHERE id=?",
                       (self.clock(), rid))
        outcome = sender(token, self.payload(row))
        with self.transaction() as db:
            retry_at = self.clock() + outcome.delay
            status = outcome.status
            if status == "retry":
                if row["attempts"] >= 2 or retry_at >= row["deadline"]:
                    status = "failed"
            if status == "invalid" and outcome.invalidated_at is not None:
                match = db.execute("""UPDATE controlled_devices SET token=NULL,generation=generation+1
                            WHERE installation=? AND generation=? AND updated<=?""",
                           (device["installation"], device["generation"], outcome.invalidated_at))
                if match.rowcount:
                    self.cancel(db, device["installation"])
            db.execute("UPDATE controlled_outbox SET status=?,reason=?,retry_at=? WHERE id=?",
                       (status, outcome.reason, retry_at, rid))
        return status

    def recommendation(self, owner, secret, sid, rid, choice=None):
        with self.transaction() as db:
            session = self.owned_session(db, owner, secret, sid)
            row = self.row(db, "SELECT * FROM controlled_outbox WHERE id=? AND session=?", rid, sid)
            if not row:
                raise HTTPException(404, "CONTROLLED_RECOMMENDATION_NOT_FOUND")
            window = self.row(db, "SELECT * FROM controlled_windows WHERE id=?", row["window"])
            device = self.check(db, session, window, row["deadline"])
            try:
                self.cipher.decrypt(device["token"])
            except InvalidToken:
                raise HTTPException(503, "DEVICE_KEY_UNAVAILABLE") from None
            if row["status"] not in ("sending", "accepted", "unconfirmed"):
                raise HTTPException(409, "NOT_DISPATCHED")
            result = self.payload(row)
            result.pop("aps")
            if choice is None:
                return dict(result, action=row["action"])
            if row["action"]:
                if row["action"] != choice.action or row["action_key"] != choice.key:
                    raise HTTPException(409, "ALREADY_CONSUMED")
            else:
                db.execute("UPDATE controlled_outbox SET action=?,action_key=?,decided_at=? WHERE id=?",
                           (choice.action, choice.key, self.clock(), rid))
            result["action"] = choice.action
            if choice.action == "SWITCH":
                result.update(origin=TRANSFER, destination=DESTINATION, mode="transit",
                              launchUntil=min(row["deadline"], int(self.clock()) + 8))
            return result
