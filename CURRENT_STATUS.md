# StayOrSwitch — Current Status

## Branch & Checkpoint State

- `main`: `226e422` (untouched, Milestone 2 baseline).
- `milestone-3a`: `85401c4` (local checkpoint preserving complete Milestone 3A work).
- `milestone-4a`: Antigravity implementation checkpoint `f7af461` followed by the independent audit checkpoint. All work is local.

## Milestone Summary

- **Milestone 1 & 1.1:** Complete (native app, expanded `RecommendationContent` notification, durable `DemoTripStore`, offline Times Square demo).
- **Milestone 2:** Complete and physical-iPhone accepted (Google Places, Google Routes, live MTA, frozen October model).
- **Milestone 3A:** Implemented and committed on `milestone-3a` (`85401c4`); automated tests green; physical-device monitoring-control closeout pending with the regenerated Release build.
- **Milestone 3B:** Loopback pilot (`backend.local_pilot --behind-tailscale --port 8444`) running behind private Tailscale Serve (`https://rahuls-macbook-pro.tailaea7ff.ts.net`, tailnet-only, Funnel off). Physical iPhone with Wi-Fi off and cellular enabled verified `GET /health` in Safari returning `{"status":"ok"}`. Authenticated app connectivity, trip restoration, **Stop monitoring**, and offline demo regression over cellular remain pending Release installation and physical-device verification.
- **Milestone 4A:** Implemented across `algo/`, `backend/`, and `mobile/` (conservative rider-state & train-hypothesis tracker, `/v2/trips/{id}/observations` batch endpoint, SQLite `trip_observations`, bounded MTA history buffer, native `TripLocation` Swift module + `with-trip-location.js`, regenerated `mobile/ios/`, explicit trip consent, local-first offline stop, optional in-app boarding confirmation, and `InferredJourneyState` contract). Independent audit passed the automated baseline. The audited signed Release was installed and launched on the physical iPhone. The backend recorded authentication with the existing app credential. Confirmation of the phone’s network mode during that request and the NYC field checks remain pending.
- **Safety flags:** `STAYORSWITCH_RIDER_ADVICE=false`, `STAYORSWITCH_PUSH_ENABLED=false`. Frozen October model (`data/artifacts/october-2026-profiles-full-train.json.gz`), November evaluation reports, and offline Times Square demo are unchanged.

## Independent audit and next gate

The [Milestone 4A audit](stayorswitch_handoff/milestone-4a-audit.md) records
the findings, fixes and assertion-level coverage. The local private backend
uses loopback port 8444. The owner already verified iPhone cellular reachability
in Safari. The audited app also authenticated successfully over private HTTPS. Confirming
cellular app access with Wi-Fi off and completing native field checks
remain separate acceptance items.

Physical 4A closeout and independently validated occupied-train and
interchange evidence remain field prerequisites for actionable advice.

## Milestone 4B

The `milestone-4b` branch implements a separate remaining-journey evaluator and
continuous private shadow traces. The first corridor is Court Square to
Borough Hall. Directional walks, egress, destination binding, progress bounds
and NYC field results are pending. See the [research runbook](stayorswitch_handoff/milestone-4b-research.md).

## Milestone 3C

The local `milestone-3c` branch implements the controlled synthetic notification
path. See the [approved plan](stayorswitch_handoff/milestone-3c-implementation-plan.md)
and [operator runbook](stayorswitch_handoff/milestone-3c-runbook.md). Physical APNs
delivery and both physical-device action paths remain acceptance requirements.
