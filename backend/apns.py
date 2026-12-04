"""Optional APNs transport for staged, signed-device testing."""
from dataclasses import dataclass
import json
import logging
import os
from threading import Lock
import time
from pathlib import Path

import httpx
import jwt

from stayorswitch.matching import _epoch


def configured_sender():
    if os.getenv("STAYORSWITCH_PUSH_ENABLED") != "true":
        return None
    team = os.environ["APNS_TEAM_ID"]
    key_id = os.environ["APNS_KEY_ID"]
    key = Path(os.environ["APNS_KEY_PATH"]).read_text()
    topic = os.environ["APNS_BUNDLE_ID"]
    base = "https://api.push.apple.com" if os.getenv("APNS_PRODUCTION") == "true" else "https://api.sandbox.push.apple.com"
    bearer, issued = None, 0

    def send(device, value):
        nonlocal bearer, issued
        now = int(time.time())
        if bearer is None or now - issued >= 2700:
            bearer = jwt.encode({"iss": team, "iat": now}, key, algorithm="ES256", headers={"kid": key_id})
            issued = now
        with httpx.Client(http2=True, timeout=5) as client:
            result = client.post(f"{base}/3/device/{device}", headers={
                "authorization": f"bearer {bearer}", "apns-topic": topic, "apns-push-type": "alert",
                "apns-expiration": str(int(_epoch(value["expires_at"]))),
                "apns-collapse-id": value["recommendation_id"],
            }, json={"aps": {"alert": "A route decision is available", "category": "TRIP_DECISION"},
                     "trip_id": value["trip_id"], "recommendation_id": value["recommendation_id"],
                     "route_version": value["route_version"]})
        if result.status_code == 410:
            return False
        if result.is_error:
            raise RuntimeError(f"APNs rejected dispatch ({result.status_code})")

    return send


def create():
    from .api import create_app
    from .controlled_notifications import read_cipher
    key_path = os.getenv("STAYORSWITCH_CONTROLLED_KEY_PATH")
    cipher = None
    if key_path:
        try:
            cipher = read_cipher(key_path)
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("Controlled notifications disabled: token protection key unavailable")
    return create_app(push=configured_sender(),
                      controlled_cipher=cipher,
                      controlled_topic=os.getenv("APNS_BUNDLE_ID", "com.stayorswitch.app"),
                      controlled_environment=os.getenv("STAYORSWITCH_CONTROLLED_ENV", "development"),
                      controlled_fake=os.getenv("STAYORSWITCH_CONTROLLED_REAL") != "true",
                      rider_advice=os.getenv("STAYORSWITCH_RIDER_ADVICE") == "true")


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str
    delay: int = 0
    invalidated_at: float | None = None


class ControlledAPNs:
    """Single topic and environment per HTTP/2 connection pool."""

    def __init__(self, *, team, key_id, key, topic, environment, client=None, clock=time.time):
        self.team, self.key_id, self.key, self.topic = team, key_id, key, topic
        self.clock = clock
        self.host = {"development": "api.sandbox.push.apple.com",
                     "production": "api.push.apple.com"}[environment]
        self.client = client if client is not None else httpx.Client(http2=True, timeout=5, trust_env=False)
        self.lock = Lock()
        self.bearer = None
        self.issued = 0

    def close(self):
        self.client.close()

    def authorization(self):
        with self.lock:
            now = int(self.clock())
            if self.bearer is None or now - self.issued >= 2700:
                self.bearer = jwt.encode({"iss": self.team, "iat": now}, self.key, algorithm="ES256",
                                         headers={"kid": self.key_id})
                self.issued = now
            return f"bearer {self.bearer}"

    def __call__(self, token, payload):
        if self.clock() >= payload["deadline"]:
            return Outcome("failed", "EXPIRED")
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        if len(encoded) > 4096:
            return Outcome("failed", "PAYLOAD_TOO_LARGE")
        identifier = payload["recommendationId"]
        try:
            response = self.client.post(f"https://{self.host}/3/device/{token}", headers={
                "authorization": self.authorization(), "apns-topic": self.topic, "apns-push-type": "alert",
                "apns-expiration": str(payload["deadline"]), "content-type": "application/json",
                "apns-id": identifier, "apns-collapse-id": identifier,
            }, content=encoded)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            return Outcome("retry", "BEFORE_SEND", 2)
        except httpx.TransportError:
            return Outcome("unconfirmed", "TRANSMISSION_UNCONFIRMED")
        if response.status_code == 200:
            return Outcome("accepted", "APNS_ACCEPTED")
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        reason = body.get("reason")
        if response.status_code == 410 and reason == "Unregistered":
            stamp = body.get("timestamp")
            return Outcome("invalid", "UNREGISTERED",
                           invalidated_at=stamp / 1000 if type(stamp) in (int, float) else None)
        if response.status_code in (429, 500, 503):
            delay = 900 if response.status_code >= 500 else 10
            header = response.headers.get("retry-after", "")
            if header.isdecimal() and len(header) < 8:
                delay = max(delay, int(header))
            return Outcome("retry", f"APNS_{response.status_code}", delay)
        safe = {"BadDeviceToken", "DeviceTokenNotForTopic", "BadTopic",
                "ExpiredProviderToken", "InvalidProviderToken", "TopicDisallowed"}
        return Outcome("failed", reason if isinstance(reason, str) and reason in safe else f"APNS_{response.status_code}")
