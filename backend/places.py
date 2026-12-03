"""Minimal server-side adapter for Places API (New)."""
from contextlib import nullcontext
import json
import os
from urllib.parse import quote

from stayorswitch.network import HttpClient

BASE = "https://places.googleapis.com/v1"


class Places:
    def __init__(self):
        self.usage = None
        self.key = os.getenv("GOOGLE_PLACES_API_KEY")

    def headers(self, mask):
        if not self.key:
            raise RuntimeError("Places credentials unavailable")
        return {"X-Goog-Api-Key": self.key, "X-Goog-FieldMask": mask}

    def autocomplete(self, query, token):
        headers = self.headers("suggestions.placePrediction.placeId,suggestions.placePrediction.structuredFormat")
        with HttpClient(timeout_seconds=8) as client, (
            self.usage.attempt("autocomplete") if self.usage else nullcontext()
        ):
            result = client.post_json(f"{BASE}/places:autocomplete", {
                "input": query, "sessionToken": token, "languageCode": "en",
                "includedRegionCodes": ["us"],
                "locationBias": {"circle": {
                    "center": {"latitude": 40.73, "longitude": -73.97}, "radius": 30000,
                }},
            }, headers)
        return [
            {"place_id": prediction["placeId"], "name": fmt["mainText"]["text"],
             "secondary": fmt.get("secondaryText", {}).get("text", "")}
            for item in json.loads(result.body).get("suggestions", [])
            if (prediction := item.get("placePrediction"))
            and (fmt := prediction.get("structuredFormat")) and "mainText" in fmt
        ][:5]

    def resolve(self, place_id, token=None):
        url = f"{BASE}/places/{quote(place_id, safe='')}"
        if token:
            url += f"?sessionToken={quote(token, safe='')}"
        headers = self.headers("id,location,formattedAddress,attributions")
        with HttpClient(timeout_seconds=8) as client, (
            self.usage.attempt("details") if self.usage else nullcontext()
        ):
            result = client.request("GET", url, headers=headers)
        place = json.loads(result.body)
        location = place["location"]
        return {
            "place_id": place["id"], "label": place["formattedAddress"],
            "latitude": location["latitude"], "longitude": location["longitude"],
            "attributions": [{"name": item["provider"], "uri": item.get("providerUri")}
                             for item in place.get("attributions", []) if item.get("provider")],
        }
