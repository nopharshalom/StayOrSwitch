from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx

from backend.api import create_app
from backend.apns import ControlledAPNs, Outcome
from backend.controlled_notifications import Controlled, Registration, SessionInput, Choice
from backend.store import Store


class ControlledTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "test.db"
        self.store = Store(self.path)
        self.addCleanup(self.store.close)
        self.now = 2000000000
        self.cipher = Fernet(Fernet.generate_key())
        self.control = Controlled(self.store, self.cipher, clock=lambda: self.now)
        self.installation = "a" * 32
        self.secret = "b" * 64
        self.registration = Registration(installation=self.installation, environment="development",
                                         topic="com.stayorswitch.app")
        self.control.register("owner", self.secret, self.registration)

    def enroll(self, key="a"):
        return self.control.enroll("owner", self.secret, SessionInput(
            installation=self.installation, fixture="times-square-v1", key=key * 32)).id

    def queue(self):
        session = self.enroll()
        self.control.arm(self.installation)
        return session, self.control.enqueue(session, "send")

    def submit(self, sid, rid, action="STAY", key="c"):
        return self.control.recommendation("owner", self.secret, sid, rid, Choice(
            action=action, key=key * 32, version=1, destination="times-square-v1"))

    def test_registration_binds_both_credentials_and_encrypts(self):
        for owner, secret in (("other", self.secret), ("owner", "d" * 64)):
            with self.assertRaises(HTTPException):
                self.control.register(owner, secret, self.registration)
        with self.assertRaises(HTTPException):
            self.control.register("owner", self.secret, self.registration.model_copy(update={"environment": "production"}))
        stored = self.control.device(self.store.db, self.installation)["token"]
        self.assertNotIn(self.installation.encode(), stored)
        self.assertEqual(1, self.control.register("owner", self.secret, self.registration))
        changed = Controlled(self.store, Fernet(Fernet.generate_key()))
        with self.assertRaisesRegex(HTTPException, "DEVICE_KEY_UNAVAILABLE"):
            changed.register("owner", self.secret, self.registration)

    def test_enqueue_and_choice_idempotency(self):
        sid, rid = self.queue()
        self.assertEqual(sid, self.enroll())
        self.assertEqual(rid, self.control.enqueue(sid, "send"))
        with self.assertRaises(HTTPException):
            self.control.enqueue(sid, "another-send")
        self.assertEqual("accepted", self.control.dispatch(rid, lambda *_: Outcome("accepted", "fake")))
        self.assertEqual("STAY", self.submit(sid, rid)["action"])
        self.assertEqual("STAY", self.submit(sid, rid)["action"])
        with self.assertRaisesRegex(HTTPException, "ALREADY_CONSUMED"):
            self.submit(sid, rid, "SWITCH")
        with self.assertRaisesRegex(HTTPException, "ALREADY_CONSUMED"):
            self.submit(sid, rid, key="e")
        self.assertEqual(0, self.store.db.execute("SELECT count(*) FROM push_outbox").fetchone()[0])

    def test_kill_and_rearm_cannot_revive_delivered_choice(self):
        sid, rid = self.queue()
        self.control.dispatch(rid, lambda *_: Outcome("accepted", "fake"))
        self.control.disarm()
        self.control.arm(self.installation)
        with self.assertRaisesRegex(HTTPException, "CONTROLLED_AUTHORIZATION_ENDED"):
            self.submit(sid, rid)

    def test_switch_preserves_fixture_destination_and_expiry(self):
        sid, rid = self.queue()
        self.control.dispatch(rid, lambda *_: Outcome("accepted", "fake"))
        result = self.submit(sid, rid, "SWITCH")
        self.assertEqual(("Queensboro Plaza subway station, Queens, NY",
                          "Times Square–42 St, Manhattan, NY", "transit"),
                         (result["origin"], result["destination"], result["mode"]))
        self.now += 120
        with self.assertRaises(HTTPException):
            self.submit(sid, rid, "SWITCH")

    def test_stop_supersession_revocation_and_expired_queue(self):
        for index, event in enumerate(("stop", "supersede", "revoke", "expire")):
            with self.subTest(event=event):
                self.control.register("owner", self.secret, self.registration)
                sid = self.enroll(str(index))
                self.control.arm(self.installation)
                rid = self.control.enqueue(sid, event)
                if event == "stop":
                    self.control.stop("owner", self.secret, sid)
                if event == "supersede":
                    self.enroll("d")
                if event == "revoke":
                    self.control.revoke("owner", self.secret, self.installation)
                if event == "expire":
                    self.now += 120
                self.assertEqual("cancelled", self.control.dispatch(rid, lambda *_: self.fail("sent after expiry")))

    def test_genuine_trip_blocks_enrollment_and_cancels_queue(self):
        _, rid = self.queue()
        trip = {"id": "real", "owner": "owner", "version": 1, "reference_id": "baseline",
                "expires": self.now + 600, "state": "ON_TRAIN", "state_expires": self.now + 60,
                "action": None, "receipts": {}, "suppressed": [], "last_sent": 0, "preview": False}
        self.store.create_trip(trip, None, None, self.now, retire_controlled=self.control.retire_for_genuine)
        self.assertEqual("cancelled", self.control.dispatch(rid, lambda *_: self.fail("overlap")))
        with self.assertRaisesRegex(HTTPException, "GENUINE_TRIP_ACTIVE"):
            self.enroll("e")
        self.assertEqual("baseline", self.store.get("real", "owner")["reference_id"])

    def test_restart_and_ambiguous_send(self):
        _, rid = self.queue()
        restarted_store = Store(self.path)
        self.addCleanup(restarted_store.close)
        restarted = Controlled(restarted_store, self.cipher, clock=lambda: self.now)
        restarted.recover()
        def interrupted(*_):
            raise InterruptedError
        with self.assertRaises(InterruptedError):
            restarted.dispatch(rid, interrupted)
        restarted.recover()
        self.assertEqual("unconfirmed", restarted.dispatch(rid, lambda *_: self.fail("duplicate")))

    def test_retry_is_bounded_and_old_invalidation_does_not_remove_new_token(self):
        _, rid = self.queue()
        for expected in ("retry", "retry", "failed"):
            self.assertEqual(expected, self.control.dispatch(rid, lambda *_: Outcome("retry", "temporary", 2)))
            self.now += 2
        service = Controlled(self.store, self.cipher, clock=lambda: self.now, fake=False)
        first = self.registration.model_copy(update={"token": "10" * 32})
        self.assertEqual(2, service.register("owner", self.secret, first))
        sid = service.enroll("owner", self.secret, SessionInput(
            installation=self.installation, fixture="times-square-v1", key="f" * 32)).id
        service.arm(self.installation)
        rid = service.enqueue(sid, "rotation")
        def rotated(*_):
            service.register("owner", self.secret, first.model_copy(update={"token": "11" * 32}))
            return Outcome("invalid", "UNREGISTERED", invalidated_at=self.now)
        service.dispatch(rid, rotated)
        device = service.device(self.store.db, self.installation)
        self.assertEqual(3, device["generation"])
        self.assertIsNotNone(device["token"])

    def test_disabled_api_restart_disarms_previously_accepted_recommendation(self):
        sid, rid = self.queue()
        self.control.dispatch(rid, lambda *_: Outcome("accepted", "fake"))
        app = create_app(evidence=object(), database=self.path, token="pilot", clock=lambda: self.now)
        with TestClient(app) as client:
            self.assertEqual(503, client.put("/v2/device/controlled", json=self.registration.model_dump(),
                                            headers={"Authorization": "Bearer pilot"}).status_code)
        self.control.arm(self.installation)
        with self.assertRaisesRegex(HTTPException, "CONTROLLED_AUTHORIZATION_ENDED"):
            self.submit(sid, rid)

    def test_authentication_and_public_boundary(self):
        app = create_app(evidence=object(), database=self.path, token="pilot", controlled_cipher=self.cipher)
        client = self.enterContext(TestClient(app))
        self.assertEqual(401, client.put("/v2/device/controlled", json=self.registration.model_dump()).status_code)
        self.assertEqual(403, client.put("/v2/device/controlled", json=self.registration.model_dump(),
                                        headers={"Authorization": "Bearer pilot"}).status_code)
        self.assertEqual(404, client.post("/v2/controlled-send").status_code)
        self.assertEqual([], self.store.db.execute("SELECT * FROM google_usage").fetchall())


class TransportTests(unittest.TestCase):
    def test_structured_http_outcomes_without_network(self):
        key = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        clock = [1000]
        values = [(200, {}), (410, {"reason": "Unregistered", "timestamp": 1000000}),
                  (400, {"reason": "BadDeviceToken"}), (429, {}), (503, {}), httpx.ReadTimeout("lost acknowledgment"),
                  httpx.ConnectError("not sent")]
        bearers = []
        def send(request):
            self.assertEqual("api.sandbox.push.apple.com", request.url.host)
            self.assertEqual("com.stayorswitch.app", request.headers["apns-topic"])
            self.assertEqual("1200", request.headers["apns-expiration"])
            self.assertEqual("alert", request.headers["apns-push-type"])
            bearers.append(request.headers["authorization"])
            value = values.pop(0)
            if isinstance(value, Exception):
                raise value
            return httpx.Response(value[0], json=value[1])
        with httpx.Client(transport=httpx.MockTransport(send)) as client:
            sender = ControlledAPNs(team="team", key_id="key", key=key, topic="com.stayorswitch.app",
                                    environment="development", client=client, clock=lambda: clock[0])
            payload = {"recommendationId": "fake", "deadline": 1200}
            outputs = [sender("deadbeef", payload) for _ in range(7)]
            self.assertEqual(["accepted", "invalid", "failed", "retry", "retry", "unconfirmed", "retry"],
                             [result.status for result in outputs])
            self.assertEqual(1000, outputs[1].invalidated_at)
            self.assertEqual(900, outputs[4].delay)
            self.assertEqual(1, len(set(bearers)))
            clock[0] = 1200
            self.assertEqual("EXPIRED", sender("deadbeef", payload).reason)
            clock[0] = 3700
            self.assertNotEqual(bearers[0], sender.authorization())
