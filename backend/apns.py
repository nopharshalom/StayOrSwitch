"""Optional APNs transport for staged, signed-device testing."""
import os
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
    return create_app(push=configured_sender(),
                      rider_advice=os.getenv("STAYORSWITCH_RIDER_ADVICE") == "true")
