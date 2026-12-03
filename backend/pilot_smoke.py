"""Run one controlled NYC preview through the running local pilot."""
import argparse
from datetime import datetime, timezone
import json
import ssl
import time
from uuid import uuid4

import httpx

from .local_pilot import DIRECTORY, read_local_settings


def run(client, query, name):
    def call(method, path, body=None):
        response = client.request(method, path, json=body)
        print(f"{method} {path.split('/')[2]} HTTP {response.status_code}", flush=True)
        if not response.is_success:
            raise SystemExit("Pilot check stopped at the first unsuccessful response.")
        return response.json()

    call("GET", "/v2/session")
    session = str(uuid4())
    results = call("POST", "/v2/places/autocomplete", {
        "query": query, "session": session,
    })["suggestions"]
    selected = next((item for item in results if name.casefold() in item["name"].casefold()), None)
    if not selected:
        raise SystemExit("No matching candidate returned. No further requests were made.")
    print("Place selected:", selected["name"], selected["secondary"])
    place = call("POST", "/v2/places/resolve", {"place_id": selected["place_id"], "session": session})
    destination = {key: place[key] for key in ("place_id", "label", "latitude", "longitude")}
    candidates = call("POST", "/v2/candidates", {
        "origin": {"label": "Near Queensboro Plaza (preview)", "latitude": 40.7513, "longitude": -73.9388},
        "destination": destination,
    })
    now = datetime.now(timezone.utc)
    routes = sorted([
        item for item in candidates["routes"] if item["supported"] and item["first_departure_at"]
        and (datetime.fromisoformat(item["first_departure_at"]) - now).total_seconds() > 15
    ], key=lambda item: (
        item["legs"][0]["mode"] != "WALK", not item["access_verified"],
        item["planned_seconds"], item["id"],
    ))
    if not routes:
        raise SystemExit(f"No supported unexpired candidate ({candidates.get('reason')}). No trip was registered.")
    route = routes[0]
    print(json.dumps({"routes": len(routes), "stay_route": route["instructions"],
                      "google_planned_seconds": route["planned_seconds"]}))
    trip = call("POST", "/v2/trips", {
        "candidate_set_id": candidates["candidate_set_id"], "selected_route_id": route["id"],
        "idempotency_key": str(uuid4()), "preview": True,
    })
    print("Trip registered:", trip["trip_id"], "Stay:", trip["reference_id"], flush=True)
    assert trip["shadow"] and trip["preview"] and trip["reference_id"] == route["id"]
    deadline = time.monotonic() + 55
    while trip["evaluation_status"] == "pending" and time.monotonic() < deadline:
        time.sleep(2)
        trip = call("GET", f"/v2/trips/{trip['trip_id']}")
    evaluation = trip["evaluation"]
    if not evaluation:
        raise SystemExit(f"Shadow evaluation unavailable (state {trip['state']}).")
    assert evaluation["reference_id"] == route["id"] and evaluation["recommendation_id"] is None
    print(json.dumps({key: evaluation[key] for key in (
        "profile_seal", "cutoff", "raw_estimates_seconds", "adjusted_estimates_seconds",
        "historical_endpoint_counts", "route_evidence", "feed_status", "comparison",
        "advice", "notification",
    )}, indent=2))
    if evaluation["raw_estimates_seconds"].get(route["id"]) is None:
        raise SystemExit("Evaluation completed with an abstention on the Stay forecast.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="HTTPS URL of the local authenticated pilot")
    parser.add_argument("--query", default="Times Square")
    parser.add_argument("--name", default="Times Square", help="Required substring of the selected place name")
    args = parser.parse_args()
    settings = read_local_settings(DIRECTORY / "server.env")
    if not all(settings.get(key) for key in ("GOOGLE_PLACES_API_KEY", "GOOGLE_ROUTES_API_KEY", "STAYORSWITCH_TOKENS")):
        parser.exit(2, "Both Google keys and the pilot token must be set locally before making live requests.\n")
    if not args.url.startswith("https://"):
        parser.exit(2, "The pilot URL must use HTTPS.\n")
    token = settings["STAYORSWITCH_TOKENS"].split(",")[0].strip()
    with httpx.Client(base_url=args.url, verify=ssl.create_default_context(cafile=str(DIRECTORY / "ca.pem")),
                      headers={"Authorization": "Bearer " + token}, timeout=18, trust_env=False) as client:
        run(client, args.query, args.name)


if __name__ == "__main__":
    main()
