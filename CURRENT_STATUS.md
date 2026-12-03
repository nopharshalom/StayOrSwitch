# StayOrSwitch — Current Status

## Branch & Checkpoint State

- `main`: `226e422` (untouched, Milestone 2 baseline).
- `milestone-3a`: `85401c4` (local checkpoint preserving complete Milestone 3A work).
- `milestone-4a`: active Milestone 4A checkpoint branch (not pushed remotely).

## Milestone Summary

- **Milestone 1 & 1.1:** Complete (native app, expanded `RecommendationContent` notification, durable `DemoTripStore`, offline Times Square demo).
- **Milestone 2:** Complete and physical-iPhone accepted (Google Places, Google Routes, live MTA, frozen October model).
- **Milestone 3A:** Implemented and committed on `milestone-3a` (`85401c4`); automated tests green; physical-device monitoring-control closeout pending with the regenerated Release build.
- **Milestone 3B:** Loopback pilot (`backend.local_pilot --behind-tailscale --port 8444`) running behind private Tailscale Serve (`https://rahuls-macbook-pro.tailaea7ff.ts.net`, tailnet-only, Funnel off). Physical iPhone with Wi-Fi off and cellular enabled verified `GET /health` in Safari returning `{"status":"ok"}`. Authenticated app connectivity, trip restoration, **Stop monitoring**, and offline demo regression over cellular remain pending Release installation and physical-device verification.
- **Milestone 4A:** Implemented across `algo/`, `backend/`, and `mobile/` (conservative rider-state & train-hypothesis tracker, `/v2/trips/{id}/observations` batch endpoint, SQLite `trip_observations`, bounded MTA history buffer, native `TripLocation` Swift module + `with-trip-location.js`, regenerated `mobile/ios/`, explicit trip consent, local-first offline stop, optional in-app boarding confirmation, and `InferredJourneyState` contract). Synthetic/unit/contract/Swift/Xcode simulator & arm64 compile checks passed; physical iPhone Release install, cellular authenticated app checks, and live NYC subway field rides remain pending.
- **Safety flags:** `STAYORSWITCH_RIDER_ADVICE=false`, `STAYORSWITCH_PUSH_ENABLED=false`. Frozen October model (`data/artifacts/october-2026-profiles-full-train.json.gz`), November evaluation reports, and offline Times Square demo are unchanged.

## Exact Next Implementation Task

1. **Independent Milestone 4A correctness audit and physical-device closeout** (before beginning Milestone 4B):
   - Audit `algo/stayorswitch/rider_tracker.py`, `backend/api.py`, `backend/monitor.py`, `backend/store.py`, and `mobile/modules/trip-location/` against all Milestone 4A causality, contradiction, privacy, and lifecycle invariants.
   - Install the regenerated signed `Release` build from `mobile/ios/StayOrSwitch.xcworkspace` onto the physical iPhone (`EXPO_PUBLIC_STAYORSWITCH_API_URL=https://rahuls-macbook-pro.tailaea7ff.ts.net`), and verify over cellular (Wi-Fi off, Tailscale connected): authenticated session, active-trip restoration, **Stop monitoring** (online & offline), `WhenInUse` consent + blue background location indicator while Google Maps is foregrounded, buffered observation recovery, and offline Times Square rich notification regression.
   - Complete NYC subway field testing (underground connectivity drop & live MTA train discrimination) when in NYC.
2. **Milestone 4B (only after Milestone 4A audit & closeout):** Remaining-journey prediction and feasible transfer evaluation consuming `InferredJourneyState`.
