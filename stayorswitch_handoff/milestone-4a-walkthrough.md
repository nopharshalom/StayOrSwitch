# Milestone 4A Walkthrough

## Changes Implemented

- **Git Checkpoint (`milestone-3a` -> `milestone-4a`):**
  - Preserved all 23 Milestone 3A files on local branch `milestone-3a` (`85401c4`), leaving `main` at `226e422` and working on `milestone-4a` with nothing pushed remotely.
- **Loopback / Tailscale Setup:**
  - Stopped LAN process `PID 59279` (`--host 100.110.158.152`), launched `backend.local_pilot --behind-tailscale --port 8444` on `127.0.0.1:8444`, verified `/health` (`200`), `/v2/session` (`401` unauthenticated / `200` authenticated). Tailscale Serve requires one-time tailnet admin approval (`https://login.tailscale.com/f/serve?node=nQEq4JX6ah11CNTRL`).
- **Algorithm (`algo/stayorswitch/rider_tracker.py`, `algo/tests/test_rider_tracker.py`):**
  - Implemented conservative pre-4B rider-state & train-hypothesis tracker separating station proximity (`NEAR_STATION` / `POSSIBLY_INSIDE_STATION`) from verified platform occupancy (`WAITING`), separating `singleton_compatible_train_id` from `confirmed_train_id`, preserving `off_plan_plausible` and missing-feed/disappearance ambiguity through underground gaps, blocking retroactive notification eligibility on delayed observations, and exporting `InferredJourneyState` for Milestone 4B.
- **Backend (`backend/contracts.py`, `backend/store.py`, `backend/feeds.py`, `backend/monitor.py`, `backend/api.py`, `backend/tests/test_observations_and_tracker.py`):**
  - Added `POST /v2/trips/{identifier}/observations` (max 100 events / 65,536 bytes, ownership, consent, `route_version`, per-event ACK/duplicate/permanent rejection, transactional SQLite `trip_observations` with logical deletion on stop/supersession, 90-min deduplicated train-feed ring buffer, restart checkpoint recovery, and OpenAPI/TS contract regeneration).
- **Native iOS & Consumer UI (`mobile/modules/trip-location/`, `mobile/plugins/with-trip-location.js`, `mobile/app.json`, `mobile/app.config.js`, `mobile/src/trip-location.ts`, `mobile/src/api.ts`, `mobile/src/live-journey.tsx`, `mobile/src/api.test.ts`):**
  - Implemented `TripLocation` Swift module (`WhenInUse` + `UIBackgroundModes: ["location"]` + iOS 17+ `CLBackgroundActivitySession`, `.completeFileProtectionUntilFirstUserAuthentication` buffer capped at 400 events with explicit `buffer_overflow`, `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` Keychain token, background `URLSession` uploads, offline immediate stop + pending server-stop sync, and `swiftc` tests), regenerated `mobile/ios/`, and wired explicit trip consent, status, and optional in-app boarding confirmation without affecting the offline demo.

## Verification Results (Post-Final Edit)

- `algo/tests`: **225 passed** (1.213s)
- `data/tests`: **122 passed** (0.066s)
- `backend/tests`: **17 passed** (2.918s)
- `algo/scripts/validate_contract.py --self-test`: **14/14 scenarios passed, 17 invalid mutations rejected**
- `backend.export_contract` vs `algo/contracts/openapi-v2.json`: **0 diff**
- Swift `DemoTripStore` + `TripLocationStore`: **both passed**
- `mobile`: `tsc --noEmit`, `expo lint`, `npm test` (**6/6 passed**), `npm run bundle:ios` (**0 secret leaks**), simulator `Release` build (`xcodebuild`), and `generic/platform=iOS` arm64 `Release` compile (`CODE_SIGNING_ALLOWED=NO`) **all passed**.
- Google usage SQLite ledger unchanged (`31 autocomplete, 21 details, 21 routes` successes).
