"""Start the local HTTPS pilot without loading secrets into the Expo process."""
import argparse
import logging
import os
from pathlib import Path

import uvicorn

from stayorswitch.network import read_local_settings
from .apns import create

DIRECTORY = Path(__file__).resolve().parent / "local" / "pilot"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--offline-check", action="store_true",
                        help="Start with both Google providers disabled for TLS and token checks.")
    parser.add_argument("--behind-tailscale", action="store_true",
                        help="Serve HTTP on loopback only. Tailscale Serve terminates private HTTPS.")
    options = parser.parse_args()
    if options.behind_tailscale and options.host != "127.0.0.1":
        parser.error("--behind-tailscale requires --host 127.0.0.1")
    settings = read_local_settings(DIRECTORY / "server.env")
    required = ("GOOGLE_PLACES_API_KEY", "GOOGLE_ROUTES_API_KEY", "STAYORSWITCH_TOKENS")
    missing = [key for key in required if not settings.get(key)
               and (not options.offline_check or key == "STAYORSWITCH_TOKENS")]
    if missing:
        parser.exit(2, "Missing local settings: " + ", ".join(missing) + "\n")
    for key in required:
        os.environ[key] = ("" if options.offline_check and key.startswith("GOOGLE_")
                           else settings[key])
    os.environ["STAYORSWITCH_RIDER_ADVICE"] = "false"
    os.environ["STAYORSWITCH_PUSH_ENABLED"] = "false"
    pilot_logger = logging.getLogger("backend.api")
    pilot_logger.setLevel(logging.INFO)
    pilot_logger.addHandler(logging.StreamHandler())
    tls = {} if options.behind_tailscale else {
        "ssl_certfile": str(DIRECTORY / "server.pem"),
        "ssl_keyfile": str(DIRECTORY / "server.key"),
    }
    uvicorn.run(create(), host=options.host, port=options.port, access_log=False, **tls)


if __name__ == "__main__":
    main()
