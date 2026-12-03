# StayOrSwitch — Milestone 4A Implementation Plan (with Milestone 3A Git Checkpoint & 3A/3B Closeout)

## Goal Description

Establish a defensible, conservative estimate of a commuter's physical journey state while Google Maps is foregrounded—collecting consented, trip-scoped iOS location observations, buffering them durably through underground gaps, and maintaining a set of plausible train hypotheses (and waiting/off-plan hypotheses) using live MTA evidence and static GTFS topology.

This plan preserves the approved Milestone 3/4 architecture, protects uncommitted Milestone 3A work via a dedicated Git checkpoint, resolves the stale generated `mobile/ios` workspace before rebuilding, closes out Milestone 3A/3B physical-device and private Tailscale Serve cellular checks, and exposes a stable inferred-state contract for Milestone 4B without prematurely implementing full on-train Stay/Switch comparison, enabling live rider advice, or enabling remote APNs push.

---

## User Review Required

> [!IMPORTANT]
> **Step 0 (Git Checkpoint) requires approval before running any Git commit/branch command.** Milestone 3A currently exists entirely as uncommitted modifications (15 modified tracked files, 8 untracked files) on `main` ahead of commit `226e422`. Before editing any file for Milestone 4A, we propose creating a dedicated checkpoint branch (or committing Milestone 3A locally on a new branch without pushing) so nothing is lost or tangled with Milestone 4A changes.

> [!WARNING]
> **Physical-device & NYC geography boundary:**
> - **Milestone 3A/3B closeout** (stopping the running LAN pilot `PID 59279`, starting `--behind-tailscale`, enabling `tailscale serve`, rebuilding the signed Release with a regenerated `mobile/ios/`, and testing over iPhone cellular) requires your physical Mac + iPhone interaction and Xcode signing team selection, and can be executed anywhere.
> - **Genuine NYC commuter subway validation** (underground connectivity loss between stations, real MTA train boarding/platform occupancy) requires physical presence on the NYC subway. If you are currently outside NYC, all Milestone 4A code, deterministic underground-gap tests, simulator/replay tests, and stationary/non-NYC native background-location buffer & permission checks proceed unblocked, while real NYC subway rides are explicitly deferred to physical acceptance.

---

## Open Questions

1. **Git checkpoint branch strategy:** Should we commit Milestone 3A to a new branch `milestone-3a-checkpoint` (keeping `main` clean at `226e422` until you choose to merge/push), or commit directly onto local `main` and branch `milestone-4a` from it? *(Recommended: commit Milestone 3A on local branch `milestone-3a` and branch `milestone-4a` from it, leaving `main` untouched until verified.)*
2. **Optional rider confirmation timing:** Should Milestone 4A include the minimal passive prompt (`"Boarded the Manhattan-bound 7?"` only when boarding is ambiguous and the app is opened/foregrounded or via local confirmation card on the active-trip view), or defer any notification prompt and show it strictly in-app on the active-trip card until Milestone 4B/3C? *(Recommended: show the optional one-tap confirmation strictly in-app on the active-trip status card when `rider_phase == "BOARDING_UNCERTAIN"`, keeping notifications completely quiet while `STAYORSWITCH_RIDER_ADVICE=false`.)*
3. **Current location & NYC testing availability:** Are you currently in NYC for live subway rides, or should live NYC commuter verification be scheduled separately after remote Milestone 4A implementation and synthetic/replay verification pass?

---

## Milestone 3A Git Checkpoint & 3A/3B Closeout Sequence

Before any Milestone 4A code changes, execute **Slice 0 (Git Checkpoint)** and **Slice 1 (Stale `mobile/ios` & Tailscale Closeout)** in order:

### Slice 0: Preserve Milestone 3A in Git (No Destructive Ops, No Push)

Audit verified from working tree:
- **15 modified tracked files:** [.env.example](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/.env.example), [README.md](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/README.md), [algo/contracts/openapi-v2.json](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/contracts/openapi-v2.json), [algo/stayorswitch/mta.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/stayorswitch/mta.py), [backend/README.md](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/README.md), [backend/api.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/api.py), [backend/contracts.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/contracts.py), [backend/feeds.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/feeds.py), [backend/places.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/places.py), [backend/store.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/store.py), [backend/tests/test_live_journey.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/tests/test_live_journey.py), [mobile/README.md](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/README.md), [mobile/app.config.js](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/app.config.js), [mobile/src/contract.generated.ts](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/src/contract.generated.ts), [mobile/src/live-journey.tsx](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/src/live-journey.tsx).
- **8 untracked source/doc/test files:** [STAYORSWITCH_TEAM_HANDOFF.md](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/STAYORSWITCH_TEAM_HANDOFF.md), [backend/local_pilot.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/local_pilot.py), [backend/monitor.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/monitor.py), [backend/pilot_smoke.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/pilot_smoke.py), [backend/usage.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/usage.py), [backend/tests/test_feeds.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/tests/test_feeds.py), [backend/tests/test_google_usage.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/tests/test_google_usage.py), [backend/tests/test_monitor.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/tests/test_monitor.py).
- **Secret & artifact exclusion verification:** [.gitignore](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/.gitignore) already excludes `.env`, `.env.*` (except `.env.example`), `.venv/`, `.venv311/`, `backend/local/`, `data/local/`, `mobile/ios/`, `mobile/dist/`, and `mobile/node_modules/`. Before staging, scan `git diff` + untracked files for any `AIza`, bearer tokens, IP-pinned local URLs, or certificate material (`server.env`, `*.pem`, `*.key`, `*.cer`, `trips.sqlite3`).
- **Branch & commit commands (after approval):**
  1. `git checkout -b milestone-3a`
  2. `git add` the exact 23 Milestone 3A files above (explicit path list; never `git add -A` blindly) and verify `git diff --cached` contains zero secrets.
  3. `git commit -m "Implement Milestone 3A continuous shadow monitoring and usage caps"`
  4. `git checkout -b milestone-4a` from `milestone-3a`.
  5. Leave `origin/main` unpushed until you explicitly authorize pushing.

---

## 1. Existing Components to Reuse

- **Algorithm & MTA infrastructure (`algo/stayorswitch/`):**
  - [mta.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/stayorswitch/mta.py): `parse_train_feed` already parses `vehicles` (`trip_identity`, `trip_id`, `route_id`, `stop_id`, `current_stop_sequence`, `current_status`, `timestamp`) and `stop_updates` (`stop_id`, `stop_sequence`, `arrival_time`, `departure_time`, `schedule_relationship`). `load_static_gtfs` already loads `stops` (`latitude`, `longitude`, `parent_station`, `location_type`), `routes`, and ordered `route_patterns`.
  - [matching.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/stayorswitch/matching.py): `_distance`, `_family_id`, `_families`, `_epoch`, `_iso`, `_line_ids`, `_choose_snapshots`, `_trip_observation_reason`, and `_timing_candidate`.
  - [data/october/labels.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/data/october/labels.py): `canonical_event_trip_id` and `source_trip_uid` (for matching trips across `start_time` jitter without peeking at outcome labels).
  - [app_evaluation.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/stayorswitch/app_evaluation.py): `assemble_template` and `evaluate_app` remain the pre-boarding scoring engine when `rider_phase` is `AT_ORIGIN` or `WAITING` (with confirmed platform).
- **Backend infrastructure (`backend/`):**
  - [api.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/api.py): Bearer token auth (`owner`), SQLite `store.lock` concurrency model, `revision` + `version` fencing in `run_shadow`, `state(trip)` projection, `tick()` background loop.
  - [feeds.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/feeds.py): `LiveEvidence.watch()` shared feed polling (`30s` lag, exponential backoff, in-flight deduplication) and `load_static()` 24h GTFS cache.
  - [store.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/store.py): WAL-mode SQLite store persisting `directional_segments`, `watch_lines`, `platforms`, `selected_pattern`, `shadow_traces`, and `purge()`.
  - [monitor.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/monitor.py): `pause_reason`, `evaluate_shadow`, `trace_for` (append-only deduplicated shadow trace ledger).
- **Mobile & native iOS architecture (`mobile/`):**
  - [DemoDecisions](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/modules/demo-decisions): Local Expo Swift module pattern (`ExpoModulesCore`, `.podspec`, `expo-module.config.json`, `swiftc` standalone unit test harness, `.completeFileProtectionUntilFirstUserAuthentication` + `.atomic` file writes).
  - [with-demo-notifications.js](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/plugins/with-demo-notifications.js): Config-plugin pattern hooking `AppDelegate.swift` and `SceneDelegate.swift` cleanly during `expo prebuild`.
  - [live-journey.tsx](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/src/live-journey.tsx): Foreground destination-search location (`expo-location`), `PlaceSearch`, `active-pilot-trip` restoration in `SecureStore`, 10s foreground polling, and **Stop monitoring** (`DELETE /v2/trips/{id}`).

---

## 2. Exact New Components and File-Level Modifications

### Algorithm (`algo/`)
- **[NEW] [rider_tracker.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/stayorswitch/rider_tracker.py):** Pure, deterministic state & hypothesis tracker (`advance_tracker`, `infer_state_summary`) taking static GTFS (`stops`, `route_patterns`), time-indexed MTA train snapshots (no future captures after observation/cutoff time), intended `directional_segments` + candidate route templates, current `TrackerState`, and sorted `Observation` records; emits updated `TrackerState`, `rider_phase`, `physical_state`, and `InferredJourneyState` (Milestone 4B interface).
- **[NEW] [test_rider_tracker.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/tests/test_rider_tracker.py):** Deterministic offline acceptance tests covering the 10-step underground-gap scenario and all 20 required edge-case scenarios.

### Backend (`backend/`)
- **[MODIFY] [contracts.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/contracts.py):** Add `ObservationInput`, `ObservationBatch`, `ObservationAck`, `RiderConfirmation`, `TrainHypothesisSummary`, and `InferredJourneyState` (Milestone 4B contract) models; add optional `inferred_state`, `physical_state`, and `confirmation_prompt` fields to `TripState`.
- **[MODIFY] [store.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/store.py):** Add `trip_observations` SQLite table (`PRIMARY KEY (trip_id, event_id)`), `record_observations(...)`, `load_observations(trip_id)`, persist `tracker_state` + `inferred_state` + `recent_departures` inside `trips.body`, and purge `trip_observations` alongside `trips` (`expires < now - 86400`).
- **[MODIFY] [feeds.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/feeds.py):** Maintain a bounded time-indexed per-feed snapshot ring buffer (last 120 minutes, pruned by `fetched_at`) inside `LiveEvidence` so out-of-order/delayed underground observations and recently departed trains can be evaluated as-of `observed_at` without peeking at future feeds or dropping departed train hypotheses.
- **[MODIFY] [api.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/api.py):**
  - Add `POST /v2/trips/{identifier}/observations` (accepting batched/single observations with `event_id`, `route_version`, `observed_at`, coordinates/accuracy, optional station/platform/line/direction confirmation).
  - Update `run_shadow` / `evaluate_shadow` / `state(trip)` to run `advance_tracker` across newly ingested observations + live feed state, separate `lifecycle` / `rider_phase` / `monitoring_health` / `physical_state` / `inferred_state`, preserve `evaluate_app` pre-boarding scoring when `rider_phase in {"AT_ORIGIN", "WAITING"}` and abstain truthfully (`RIDER_PHASE_UNSUPPORTED` / `ON_TRAIN_COMPARISON_PENDING_4B`) once boarding is ambiguous or `ON_TRAIN`.
  - Add `DELETE /v2/trips/{identifier}` and supersession cleanup to mark tracker inactive and allow purging stored coordinate payloads while keeping aggregate non-PII `shadow_traces`.
- **[MODIFY] [monitor.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/monitor.py):** Update `pause_reason` and `trace_for` to record `physical_state`, `hypothesis_count`, `candidate_train_ids` (service-qualified IDs, no raw GPS PII in traces), and abstention/ambiguity reasons.
- **[MODIFY] [algo/contracts/openapi-v2.json](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/contracts/openapi-v2.json) & [mobile/src/contract.generated.ts](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/src/contract.generated.ts):** Regenerate via `backend.export_contract` and `npm run contracts`.
- **[NEW] [test_observations_and_tracker.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/tests/test_observations_and_tracker.py):** Backend integration tests for `/v2/trips/{id}/observations` idempotency, out-of-order & delayed uploads, concurrent `run_shadow` revision fencing, restart recovery, stop/supersession, and API contract parity.

### Mobile & Native iOS (`mobile/`)
- **[NEW] `mobile/modules/trip-location/`:**
  - [expo-module.config.json](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/modules/trip-location/expo-module.config.json)
  - [ios/TripLocation.podspec](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/modules/trip-location/ios/TripLocation.podspec)
  - [ios/TripLocationStore.swift](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/modules/trip-location/ios/TripLocationStore.swift): Pure Swift durable buffer + session state + retry queue (`FileProtectionType.completeUntilFirstUserAuthentication`) + Keychain helper (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`) + unit-testable state transitions.
  - [ios/TripLocationManager.swift](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/modules/trip-location/ios/TripLocationManager.swift): `CLLocationManager` + iOS 17+ `CLBackgroundActivitySession` + adaptive accuracy/distance filter + `URLSessionConfiguration.background` uploader (`handleEventsForBackgroundURLSession`).
  - [ios/TripLocationModule.swift](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/modules/trip-location/ios/TripLocationModule.swift): Expo module bridge (`startSession`, `stopSession`, `syncTripState`, `flushPending`, `getStatus`, `clearCredentials`, `onObservationStatus` event).
  - [tests/main.swift](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/modules/trip-location/tests/main.swift): Standalone `swiftc` tests for durable observation queue, idempotent ACK pruning, adaptive filter thresholds, expiry/stop teardown, and Keychain/redaction invariants (no Xcode required).
- **[NEW] [with-trip-location.js](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/plugins/with-trip-location.js):** Reproducible Expo config plugin injecting `UIBackgroundModes: ["location"]` (via plugin or coordinating with `expo-location`), `AppDelegate.swift` `application(_:handleEventsForBackgroundURLSession:completionHandler:)` wiring to `TripLocationManager.shared`, and cold-launch reconciliation.
- **[MODIFY] [app.json](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/app.json) & [app.config.js](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/app.config.js):** Register `./plugins/with-trip-location`, preserve `locationWhenInUsePermission` (and `isIosBackgroundLocationEnabled: true` while keeping `locationAlwaysPermission: false` and `locationAlwaysAndWhenInUsePermission: false`—see §3 on `WhenInUse` + `CLBackgroundActivitySession`).
- **[MODIFY] [live-journey.tsx](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/src/live-journey.tsx) & [api.ts](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/src/api.ts):**
  - Add one-time explicit trip-scoped monitoring consent disclosure before starting a continuous trip.
  - Start native `TripLocation` session while foregrounded immediately after `POST /v2/trips` succeeds (`continuous: true`) and before opening Google Maps.
  - Synchronize `stopMonitoring()`, supersession, server-reported `EXPIRED`/`COMPLETED`/`STOPPED`, and permission revocation with `TripLocation.stopSession()`.
  - Display truthful status (including buffered pending upload count, permission revoked warning, or optional in-app boarding confirmation `"Boarded the Manhattan-bound 7?"` -> `POST /v2/trips/{id}/observations` with `source: "RIDER_CONFIRMATION"`).
  - Keep `DemoHome` ([index.tsx](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/src/app/index.tsx)) completely free of location permissions or `TripLocation` calls.

---

## 3. Native Location Architecture

```mermaid
flowchart LR
    FG["StayOrSwitch Foregrounded"] --> Consent["Explicit Trip-Scoped Consent"]
    Consent --> Auth["When-In-Use Auth + Precise Check"]
    Auth --> StartTrip["POST /v2/trips (continuous=true)"]
    StartTrip --> NativeStart["TripLocation.startSession (Foreground)"]
    NativeStart --> Session["CLLocationManager + CLBackgroundActivitySession"]
    NativeStart --> Maps["Open Google Maps"]
    Session -->|"Filter ~50m / adaptive"| Buffer["Protected File Buffer (completeUntilFirstUserAuthentication)"]
    Buffer -->|"URLSession Background + Foreground Flush"| Upload["POST /v2/trips/{id}/observations"]
    Upload -->|"200 OK (acked event_ids)"| Prune["Prune Acked Events"]
    Upload -->|"404 / 410 / STOPPED / EXPIRED"| Teardown["Invalidate Session & Purge Buffer"]
```

Verified Apple Core Location behavior (Xcode 27.2 / iOS 16.4+ deployment target in [Podfile](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/ios/Podfile#L25)):

1. **Minimum necessary authorization (`When In Use`):** StayOrSwitch requests only `requestWhenInUseAuthorization()` (no `Always` prompt). Because the rider starts the trip **while StayOrSwitch is foregrounded**, instantiating `CLBackgroundActivitySession` (`#available(iOS 17.0, *)`) together with `CLLocationManager` (`allowsBackgroundLocationUpdates = true`, `showsBackgroundLocationIndicator = true`, `pausesLocationUpdatesAutomatically = false`) and `UIBackgroundModes: ["location"]` permits continuous location delivery while Google Maps is foregrounded or the phone is locked, with the system's explicit blue status-bar indicator.
2. **Foreground start & Maps handoff:** `TripLocation.startSession(...)` is called synchronously on `POST /v2/trips` success *before* `Linking.openURL(...)` switches to Google Maps, guaranteeing the session begins while StayOrSwitch is `.foregroundActive`.
3. **Adaptive accuracy & distance filtering:**
   - **Initial / origin / transfer / uncertain phase** (`desiredAccuracy = kCLLocationAccuracyNearestTenMeters`, `distanceFilter = 25`–`50` m; starting hypothesis `50` m as baseline moving to `25` m only while `approaching_station` or `boarding_uncertain` within 300 m of planned station/transfer): balances NYC station-entry resolution against GPS multipath.
   - **Confirmed riding / high-speed or stationary dwell:** relaxes `desiredAccuracy` to `kCLLocationAccuracyHundredMeters` with `distanceFilter = 50`–`100` m (and deduplicates stationary jitter if `< 25` m displacement within 60 s unless heartbeat interval ≥ 60 s elapses so server `RIDER_EVIDENCE_EXPIRED` stays informed above ground).
   - **Activity type:** `CLActivityType.otherNavigation` (or `.fitness` when walking) without requiring `NSMotionUsageDescription` (`motionUsagePermission: false` stays preserved).
4. **Accuracy & quality filtering:** Capture `latitude`, `longitude`, `horizontalAccuracy`, `speed`, `course`, `timestamp` (`location.timestamp.timeIntervalSince1970`), and `isReducedAccuracy` (`manager.accuracyAuthorization == .reducedAccuracy`). Never discard coarse readings silently—upload with `horizontal_accuracy_meters` and `reduced_accuracy` flag so the backend widens spatial uncertainty circles or abstains cleanly instead of faking precision.
5. **Permission revocation & reduced accuracy handling:** `locationManagerDidChangeAuthorization` detects `.denied`, `.restricted`, or downgrade to `.reducedAccuracy`. If revoked, immediately invalidate `CLBackgroundActivitySession`, persist a local `PERMISSION_REVOKED` observation/status flag, emit `onObservationStatus` to JS, and notify backend if reachable so monitoring transitions cleanly to `PAUSED` (`RIDER_PERMISSION_REVOKED`).
6. **Automatic termination, force-quit & cold launch:**
   - **Stop / Expiry / Supersession:** `TripLocation.stopSession()`, `expiresAt` timer, or any server response indicating `STOPPED`, `COMPLETED`, `EXPIRED`, or `404`/`410` calls `stopUpdatingLocation()`, `backgroundActivitySession?.invalidate()`, cancels pending `URLSession` tasks for that trip, and deletes the trip's buffered coordinates.
   - **Force-quit behavior (explicit iOS boundary):** If the user swipes StayOrSwitch away from the app switcher, iOS immediately terminates the process and invalidates `CLBackgroundActivitySession` (there is no iOS mechanism to revive background location after user force-quit). Any observations already flushed to `observation-buffer.json` remain safely persisted; on the next cold launch, `TripLocationModule` / `live-journey.tsx` reconciles `active-pilot-trip` against `GET /v2/trips/{id}`—uploading remaining unacked observations if the trip is still `ACTIVE`, or immediately purging the stale buffer if the trip has ended/expired.
7. **Preserving foreground search location:** `expo-location`'s `getLastKnownPositionAsync` / `getCurrentPositionAsync` in [live-journey.tsx](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/src/live-journey.tsx#L239-L266) remains untouched for initial origin resolution.

---

## 4. Observation Buffering and Upload Design

1. **Protected durable queue (`TripLocationStore.swift`):**
   - Stored in `Application Support/StayOrSwitch/trip-observations.json` written with `[.atomic, .completeFileProtectionUntilFirstUserAuthentication]` (accessible while phone is locked in a pocket after first unlock).
   - Schema: `{ tripId, routeVersion, apiBaseUrl, expiresAt, observations: [PendingObservation], lastAckedRevision }`.
   - Cap buffer at `500` observations per trip (dropping oldest redundant stationary heartbeats only if buffer exceeds cap while preserving first/last/transition fixes) to bound disk/payload size.
   - Each `PendingObservation` carries a client-generated `event_id: UUID().uuidString`, `trip_id`, `route_version`, `observed_at` (Core Location sample timestamp in UTC epoch seconds), `recorded_at` (device clock at sample callback), `source`, `latitude`, `longitude`, `horizontal_accuracy_meters`, `speed_meters_per_second`, `course_degrees`, `reduced_accuracy`.
2. **Locked-device credential access:**
   - Existing `expo-secure-store` stores `pilot-credential` with default `WHEN_UNLOCKED` accessibility, which Keychain blocks when the phone is locked.
   - On `TripLocation.startSession(...)`, JS passes the current token + HTTPS base URL into `TripLocationStore`, which stores the scoped session credential in iOS Keychain under `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` (and clears it on `stopSession` / logout / `401`). Never write bearer tokens or API keys to JSON files, `UserDefaults`, or logs.
3. **Background `URLSession` + coalesced batch upload:**
   - Coalesce uploads: trigger immediate upload on phase-relevant events (entering station radius, departure window, regaining connectivity via `NWPathMonitor`) or at most every `20`–`30` seconds while moving above ground, batching up to `50` queued observations per `POST /v2/trips/{id}/observations` JSON file upload using `URLSessionConfiguration.background(withIdentifier: "com.stayorswitch.app.observations")` (`isDiscretionary = false`, `sessionSendsLaunchEvents = true`).
   - Implement `application(_:handleEventsForBackgroundURLSession:completionHandler:)` in `AppDelegate.swift` via `with-trip-location.js` so background upload completions wake the app cleanly to prune acknowledged `event_id`s from `trip-observations.json`.
   - **Retry & backoff:** On offline / `5xx` / timeout, retain observations in the durable queue and retry via `NWPathMonitor` availability + capped exponential backoff (`15s, 30s, 60s, 120s`). On HTTP `401`, stop uploading and surface auth failure; on `404`/`410` or `lifecycle != "ACTIVE"`, immediately terminate the native location session and purge the local buffer.

---

## 5. Backend Contracts and Migrations

1. **Preserve `/v2/trips/{id}/check-ins` & add `/v2/trips/{id}/observations` ([backend/contracts.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/contracts.py), [backend/api.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/api.py)):**
   - Keep `POST /v2/trips/{id}/check-ins` backwards-compatible so all existing tests (`test_trip_api.py`, `test_monitor.py`) and Milestone 1/3A tools continue passing untouched.
   - Add `POST /v2/trips/{identifier}/observations` accepting `ObservationBatch`:
     ```python
     class ObservationEvent(Input):
         event_id: UUID
         route_version: int = Field(ge=1)
         observed_at: float = Field(allow_inf_nan=False)
         source: Literal["IOS_BACKGROUND_LOCATION", "IOS_FOREGROUND_LOCATION", "RIDER_CONFIRMATION", "PERMISSION_STATUS"]
         latitude: float | None = Field(default=None, ge=-90, le=90)
         longitude: float | None = Field(default=None, ge=-180, le=180)
         horizontal_accuracy_meters: float | None = Field(default=None, ge=0, le=50000)
         speed_meters_per_second: float | None = Field(default=None, ge=0, le=100)
         course_degrees: float | None = Field(default=None, ge=0, le=360)
         reduced_accuracy: bool = False
         permission_revoked: bool = False
         station_stop_id: str | None = None
         platform_stop_id: str | None = None
         reported_line: str | None = Field(default=None, max_length=16)
         reported_direction: Literal["N", "S"] | None = None
     ```
   - **Receipt vs. observation time:** Server assigns `received_at = clock()` on ingestion. Reject obviously future observations (`observed_at > received_at + 10`) with per-event rejection reason (`FUTURE_OBSERVATION_TIME`) rather than crashing an entire valid batch; accept delayed observations (`observed_at <= received_at - 90` or `observed_at <= last_cutoff`) flagged `delayed = True`.
   - **Idempotency & ordering:** Deduplicate via `INSERT OR IGNORE INTO trip_observations (trip_id, event_id, ...)` under `store.lock`. Only when at least one new non-duplicate event for an active, non-stopped, non-superseded trip is inserted, increment `trip["revision"] += 1`, set `pending = True`, update `trip["last_received_at"]`, and persist `trip`. Out-of-order arrivals sort chronologically by `(observed_at, received_at, event_id)` during tracker evaluation.
2. **SQLite additive migration ([backend/store.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/backend/store.py)):**
   - Add `CREATE TABLE IF NOT EXISTS trip_observations (trip_id TEXT NOT NULL, event_id TEXT NOT NULL, route_version INTEGER NOT NULL, observed_at REAL NOT NULL, received_at REAL NOT NULL, source TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (trip_id, event_id))` and index `(trip_id, observed_at)`.
   - Persist compact `tracker_state`, `physical_state`, and `inferred_state` inside `trips.body` (excluding addresses/Google payloads, retaining only station/segment IDs and hypothesis summaries).
   - **Privacy-bounded retention & purge:** On `DELETE /v2/trips/{id}`, trip expiry (`purge`), or supersession, delete raw coordinate payloads from `trip_observations` (`DELETE FROM trip_observations WHERE trip_id=?` or scrub `lat/lon` immediately after `END`/`EXPIRED` and drop rows on 24h purge). Never write raw coordinates into `shadow_traces` or logs.
3. **Restart restoration:** On `create_app` startup, `store.restore(clock())` restores `tracker_state` + `trip_observations` for active continuous trips so hypothesis tracking survives backend restarts even while `request` (Google raw route context) remains `None`.

---

## 6. Rider-State Transition Model

Maintain strict separation across seven independent concepts in `TripState`:

| Field | Domain / Meaning |
|---|---|
| `lifecycle` | `"ACTIVE" \| "COMPLETED" \| "STOPPED" \| "EXPIRED"` (session control) |
| `rider_phase` | `"AT_ORIGIN" \| "APPROACHING_STATION" \| "WAITING" \| "BOARDING_UNCERTAIN" \| "POSSIBLY_RIDING" \| "RIDING" \| "APPROACHING_TRANSFER" \| "TRANSFERRING" \| "DIVERGED" \| "UNKNOWN" \| "COMPLETED" \| "STOPPED" \| "EXPIRED"` |
| `monitoring_health` | `"EVALUATING" \| "PAUSED" \| "DEGRADED" \| "ENDED"` |
| `physical_state` | Structured inference summary (`confirmed_origin`, `approaching_station`, `waiting_platform`, `boarding_uncertain`, `possibly_riding`, `riding_confirmed`, `approaching_transfer`, `transferring`, `unknown_or_diverged`, `completed_or_stopped`) |
| `reference_id` / `route_version` | Confirmed intended Stay route (never mutated by physical movement alone) |
| `accepted_alternative` | Explicit user action (`SWITCH` target) — stays `null` in shadow mode |
| `confirmed_route_change` | Physical confirmation only when post-transfer/off-plan evidence matches an alternative |

```mermaid
stateDiagram-v2
    [*] --> AT_ORIGIN: "Fresh origin <= 60s"
    AT_ORIGIN --> APPROACHING_STATION: "Moving toward boarding station"
    AT_ORIGIN --> UNKNOWN: "Origin evidence expired"
    APPROACHING_STATION --> WAITING: "Inside station radius + dwell + pre-departure"
    APPROACHING_STATION --> BOARDING_UNCERTAIN: "Inside station/departure window overlapped"
    WAITING --> BOARDING_UNCERTAIN: "Compatible train departure <= observed_at"
    BOARDING_UNCERTAIN --> WAITING: "Fresh station dwell after all candidate departures"
    BOARDING_UNCERTAIN --> POSSIBLY_RIDING: "Left station or underground gap after departure"
    POSSIBLY_RIDING --> RIDING: "Downstream fix matches >=1 compatible train"
    POSSIBLY_RIDING --> DIVERGED: "Downstream fix contradicts all route trains"
    RIDING --> APPROACHING_TRANSFER: "Matched train nears transfer stop (multi-leg)"
    APPROACHING_TRANSFER --> TRANSFERRING: "Dwell/exit at transfer station"
    TRANSFERRING --> BOARDING_UNCERTAIN: "Next leg departure window"
    RIDING --> COMPLETED: "Egress / destination station exit verified"
    AT_ORIGIN --> DIVERGED: "Moved > tolerance off route corridor"
    UNKNOWN --> POSSIBLY_RIDING: "Late/post-gap fix matches corridor"
```

**Core state invariants:**
- **Never equate scheduled/forecast departure with physical boarding:** When a compatible train's departure window passes while the rider was at/near the station (or during an underground gap), transition to `BOARDING_UNCERTAIN`—keeping both `"STILL_WAITING"` and each departed compatible train in the active hypothesis set.
- **Station proximity ≠ occupancy:** Stationary presence near a station without movement down the corridor keeps `"STILL_WAITING"` plausible and does not resolve `"RIDING"`.
- **Pre-boarding ETA boundary:** `evaluate_app` scores Stay/Switch only while `rider_phase in {"AT_ORIGIN", "WAITING"}` with fresh rider and route context; once `rider_phase` enters `BOARDING_UNCERTAIN`, `POSSIBLY_RIDING`, `RIDING`, `TRANSFERRING`, or `DIVERGED`, pre-boarding scoring cleanly pauses (`evaluation = None`, `monitoring_health = "PAUSED"`, `monitoring_reason = "RIDER_PHASE_UNSUPPORTED"` or `"ON_TRAIN_COMPARISON_PENDING_4B"`) while the tracker and MTA watcher continue running.

---

## 7. Train-Hypothesis Algorithm and Invariants

Implemented in [algo/stayorswitch/rider_tracker.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/stayorswitch/rider_tracker.py):

### Hypothesis Representation
The tracker maintains a set `H` of non-contradicted hypotheses:
1. **`STILL_WAITING`:** Rider has not boarded yet (ready at `from_stop_id` from `ready_at` onward).
2. **Train hypotheses (`TRAIN`):** One per compatible train observed in as-of MTA snapshots during the boarding window `[origin_ready_at - clock_tol, max_observed_at]`:
   - `canonical_id`: `canonical_event_trip_id(trip)` when available, else `trip["id"]` (retaining agency, feed, `start_date`, actual `route_id`, `raw_trip_id`, `start_time` where known, directional `from_stop_id` / `to_stop_id`, and ordered `stop_sequence`).
   - `service_pattern`: Ordered list of `(stop_id, station_family_id, lat, lon, predicted/observed arrival & departure bounds)`.
   - `feasible_stop_interval`: `[min_stop_idx, max_stop_idx]` + `[earliest_board_at, latest_board_at]` + `last_mta_seen_at` + `status` (`ACTIVE_IN_FEED | DROPPED_AFTER_BOARDING_WINDOW | COMPLETED_IN_FEED`).
   - Includes **both** the intended Stay service (`leg["route_ids"]`) **and** shared-track services serving the same directional boarding stop and corridor stops (e.g., N/W/Q/R or local/express sharing stations along the corridor) tagged `on_intended_route: bool` vs. `shared_track_alternative: bool`.
3. **`OFF_PLAN_OR_UNKNOWN`:** Explicit fallback hypothesis retained when observations contradict all tracked trains (or GPS is missing/coarse/revoked).

### Step-by-Step Deterministic Update (`advance_tracker`)
Given chronological observations `obs` (filtered strictly to `obs.observed_at <= cutoff`) and as-of MTA snapshots `S(<= obs.observed_at)` from `LiveEvidence`'s history buffer:

1. **Candidate train harvesting (as-of):** From train snapshots up to `obs.observed_at`, add any fresh train calling at the leg's directional boarding station (or shared-track alternatives from the same station family + same cardinal direction `N`/`S`) whose boarding departure falls in `[earliest_possible_arrival_at_station - clock_tol, obs.observed_at + clock_tol]`. Deduplicate aliases using `canonical_event_trip_id` (`data/october/labels.py`) so GTFS-RT `start_time` jitter merges into the same physical run rather than spawning phantom duplicates.
2. **Feed-disappearance protection:** Never prune a `TRAIN` hypothesis solely because it disappears from a later MTA snapshot (trains drop off the feed on terminal arrival, express reroute, or transient feed glitch). Retain its last observed stop/time profile and mark `feed_disappeared_at`; only prune if **affirmative physical evidence** contradicts it.
3. **Spatial-temporal intersection (conservative radius `R = max(50.0, obs.horizontal_accuracy_meters * 1.5 + 35.0)`):**
   - For each active hypothesis `h` at `obs.observed_at`:
     - **`STILL_WAITING`:** Contradicted *only* when a fresh, accurate (`reduced_accuracy == False`, `accuracy <= 200 m`) observation places the rider strictly outside `origin_station_radius + R` along the downstream corridor (or speed/displacement across consecutive fixes shows subway travel past the origin station, or rider submits an explicit `"RIDER_CONFIRMATION"` of boarding). If the rider is merely stationary at/near the station or underground (no GPS), `STILL_WAITING` **survives**.
     - **`TRAIN` hypothesis `h`:** Compute `h`'s plausible stop-index sub-interval `[i_low, i_high]` at `obs.observed_at` from as-of `stop_updates` + `vehicles` (`current_stop_sequence`, `stop_id`, `current_status`), plus a conservative travel-time tolerance (`±180 s` when feed prediction is fresh; widened when feed is stale or dropped, never eliminating on stale MTA alone!).
       - *Boarding feasibility check:* `h` cannot be boarded if `h.departure_at_boarding < rider_earliest_station_reach_at - clock_tol` (prevents missed departure from entering `H`).
       - *Contradiction check:* Prune `h` **only** if:
         - (a) `obs` has adequate accuracy (`<= 300 m`) and places the rider at a station/corridor stop strictly incompatible with *any* stop in `h`'s plausible interval `[i_low, i_high]` + inter-station segment geometry (e.g., wrong direction, express train that skips observed intermediate station when rider dwelled/exited there, or rider still at origin well after `h` is positively observed several stations downstream in `vehicles` / past stops); OR
         - (b) `obs` proves opposite-direction progression relative to `h.direction`; OR
         - (c) `h` had a `NO_SERVICE` / `CANCELED` stop at the boarding station **before** `h` ever departed (`STOP_SKIPPED` / `TRIP_CANCELED` confirmed prior to departure window).
       - *Express / local & shared-track discrimination:* When express and local trains overlap at shared stops (e.g., Astoria Blvd -> Queensboro Plaza or 59 St -> 14 St), both remain in `H` until an observation near a local-only stop (or timing separation after an express run) contradicts one of them.
       - *Rider confirmation (`"Boarded the Manhattan-bound 7?"`):* Intersects `H` to retain trains matching `(reported_line, reported_direction)` (still retaining multiple departures if more than one train of that line departed plausibly; never artificially collapsing to a singleton without discriminating evidence!).
   - **Delayed evidence guard:** If an observation arrives delayed (`received_at - observed_at > 90` s or behind the latest evaluated `cutoff`), replay it chronologically in the tracker state to refine the current physical belief (`last_observed_at`, `tracker_state`), **and mark `retroactive_advice_blocked = True`** on historical ticks—never retroactively altering past recommendations or firing late notifications for passed cutoffs.
4. **Singleton resolution & broad-set abstention:**
   - Resolve `occupied_train_id` to a singleton **only** when `STILL_WAITING` is contradicted, `len(compatible_trains) == 1`, positive movement/downstream evidence supports boarding, and `off_plan` is not independently indicated.
   - If `len(compatible_trains) > 1` (or `STILL_WAITING` remains plausible, or `reduced_accuracy` / missing MTA feed prevents discrimination), set `rider_phase = "BOARDING_UNCERTAIN"` or `"POSSIBLY_RIDING"`, emit `occupancy_confidence = "AMBIGUOUS"` and explicit `abstention_reasons` (e.g., `MULTIPLE_COMPATIBLE_TRAINS`, `UNDERGROUND_OBSERVATION_GAP`, `BOARDING_NOT_CONFIRMED`).
   - If `len(compatible_trains) > MAX_PLAUSIBLE_TRAINS` (e.g., `> 6` due to long gap / degraded accuracy), collapse summary to `"BROAD_AMBIGUITY_ABSTAIN"` rather than silently truncating valid trains.

### Formal Invariants
- **Causal as-of invariance:** Processing snapshot/observation at `t` never reads MTA snapshots with `fetched_at > t` or future observations with `observed_at > t`.
- **Non-elimination without contradiction:** If observations cease (`[t0, t0 + Δ]` gap), the surviving hypothesis set `H` cannot shrink solely from lack of GPS updates or train disappearance from the feed.
- **Monotonic replay invariance:** Delivering the exact same set of observations `(event_id, observed_at, ...)` out-of-order or duplicated yields the exact same terminal `TrackerState` once all events up to `T` have been ingested.
- **Service-date rollover safety:** Overnight trips crossing `00:00 America/New_York` (or GTFS `24:xx:xx` start times) remain uniquely keyed by `(feed_id, start_date, route_id, raw_trip_id)`.

---

## 8. Underground-Gap and Additional Acceptance Tests

### Primary Required Test: 10-Step Deterministic Underground-Gap Test ([test_rider_tracker.py](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/algo/tests/test_rider_tracker.py))

1. **Setup (`t=0`):** Rider confirms Astoria Blvd → Times Square (`N` route). Multiple compatible `N` trains (`N1` at `t=+120s`, `N2` at `t=+360s`, plus shared-track `W1` at `t=+240s`) exist in as-of MTA feeds.
2. **Platform arrival (`t=+60s`):** Accurate GPS (`accuracy=15m`) confirms rider at Astoria Blvd (`WAITING`). Hypothesis set holds `{STILL_WAITING}` (`N1`, `N2`, `W1` future).
3. **Ambiguous boarding window (`t=+120s..+400s`):** `N1`, `W1`, and `N2` departure windows pass while GPS/network drop (`underground` / tunnel loss). No observations arrive for 7 minutes.
4. **During gap (`t=+420s`):** Verify tracker retains `{STILL_WAITING, N1, W1, N2}` in `H`, `rider_phase == "BOARDING_UNCERTAIN"` (or `"POSSIBLY_RIDING"` after station dwell window, with `occupied_train_id is None`), and **never guesses a singleton train**. Even if `N1` drops off the feed at `t=+400s`, `N1` stays in `H`.
5. **Surfacing / delayed upload (`t=+540s`):** Connectivity returns; phone uploads buffered observations (`obs_A` at `t=+450s` near Queensboro Plaza, `obs_B` at `t=+510s` near Lexington Ave/59 St with `accuracy=25m`, and live `obs_C` at `t=+540s` near 5 Av/59 St).
6. **Contradiction pruning:** `obs_A..obs_C` contradict `STILL_WAITING`, `W1` (if `W1` had not reached 59 St yet or diverged), and `N2` (still at Queensboro Plaza in MTA snapshot at `t=+540s`), leaving only `{N1}`.
7. **Positive resolution:** `rider_phase == "RIDING"`, `occupied_train_id == N1.canonical_id`, `feasible_stop_interval` updated to `[39th Av..5 Av/59 St]` bounds.
8. **No retroactive recommendation:** Verify `retroactive_advice_blocked == True` for `obs_A`/`obs_B` and zero historical notification triggers are emitted for `t=+450s` or `t=+510s`.

### Complete 20-Case Acceptance Matrix

| Scenario | Input Conditions | Expected `rider_phase` / Hypotheses / Abstention |
|---|---|---|
| 1. **Missed departure** | Rider still stationary 400m from station after `T1` departs | `T1` pruned (`DEPARTS_BEFORE_READY`); `STILL_WAITING` retained; later `T2` admitted |
| 2. **Wrong direction** | Rider progresses `103N -> 101N` on `S`-bound plan | Intended `S` trains contradicted; `DIVERGED`, `WRONG_DIRECTION` |
| 3. **Shared-track service** | Intended `N` vs `W` on shared corridor stops | Both `N` and `W` retained in `H`; `W` flagged `shared_track_alternative=True`; `AMBIGUOUS` until divergence |
| 4. **Express/local ambiguity** | Express `7X`/`4`/`2` vs local `7`/`6`/`1` between express stations | Both in `H`; local-only stop dwell/fix eliminates express; bypassing local stop eliminates local |
| 5. **Skipped station** | Feed marks `SKIPPED` at rider's target alighting stop for `T1` | `T1` flagged `TARGET_STOP_SKIPPED`; if rider already aboard `T1`, retained with `ALIGHTING_SKIPPED` warning |
| 6. **Train reroute** | MTA stop_updates show `T1` running via alternate trunk stops | Pattern dynamically uses live `stop_updates` (`mta.py`), updates reachable stations, flags `REROUTED_SERVICE` |
| 7. **Changed / missing train ID** | Feed mutates `start_time` jitter or omits `trip_id` (`ADDED`) | `canonical_event_trip_id` merges jitter; missing/unidentifiable ID stays non-singleton with `UNRESOLVED_TRAIN_IDENTITY` |
| 8. **Service-date rollover** | `23:55` → `00:15 America/New_York` (`start_date` previous day) | `MTA:...:YYYYMMDD:...` stays unified; no midnight drop or duplicate collision |
| 9. **Stale MTA evidence** | Train feed `> 180s` old | Tracker widens/freezes time propagation (`STALE_TRAIN_FEED`), refuses false pruning, `monitoring_health="DEGRADED"` |
| 10. **Stale rider evidence** | No rider observation for `> 90s` above ground | `monitoring_health="PAUSED"` (`RIDER_EVIDENCE_EXPIRED`), pre-boarding ETA cleared, plausible hypotheses preserved conservatively |
| 11. **Out-of-order observations** | `obs(t=300)` arrives before `obs(t=180)` | Sorted by `observed_at`, re-evaluated deterministically; final state identical to in-order delivery |
| 12. **Duplicate observations** | Same `event_id` POSTed twice (`retry`) | `trip_observations` `INSERT OR IGNORE`; `revision` unchanged; HTTP 200 idempotent ACK |
| 13. **Approximate location** | `reduced_accuracy=True` or `horizontal_accuracy_meters=1200` | Enlarges spatial circle `R`; cannot contradict nearby trains or prove boarding (`LOW_ACCURACY_ABSTAIN`) |
| 14. **Permission revocation** | `permission_revoked=True` / `authorizationStatus == .denied` | Native session stops; backend sets `PAUSED` (`RIDER_PERMISSION_REVOKED`), `evaluation=None` |
| 15. **Trip expiry** | `clock() >= trip["expires"]` | `lifecycle="EXPIRED"`, native client receives `410`/state and stops `CLLocationManager` + purges buffer |
| 16. **Stop during processing** | `DELETE /v2/trips/{id}` while `run_shadow` / upload in flight | Revision/state check aborts commit; `trip_observations` scrubbed; native buffer cleared |
| 17. **Backend restart** | `create_app` restarted mid-trip | Active trip + `tracker_state` + `trip_observations` restored from SQLite; tracker resumes while `ROUTE_CONTEXT_UNAVAILABLE` pauses Google-dependent comparison |
| 18. **Application force-quit** | Simulated app kill & cold relaunch while trip `ACTIVE` | Buffered unacked events preserved in `.completeFileProtectionUntilFirstUserAuthentication`; cold launch reconciles `GET /v2/trips/{id}` and flushes or purges |
| 19. **Route divergence** | Rider walks/rides onto completely different corridor | All route trains contradicted; `rider_phase="DIVERGED"`, `off_plan_hypothesis=True` |
| 20. **Observation recovery after offline period** | 30 batched offline fixes uploaded in one call | Batch deduplicated, chronologically replayed, prunes contradicted trains, advances `tracker_state` cleanly |

---

## 9. Security, Privacy, Permissions, and Battery Considerations

- **No raw GPS in logs or `shadow_traces`:** Server logs and `shadow_traces` store only discretized station/segment IDs, hypothesis counts, `accuracy_bucket` (e.g., `"FINE" | "COARSE"`), `rider_phase`, and `monitoring_reason`—never raw `lat/lon`, addresses, or bearer tokens.
- **Short retention:** `trip_observations` raw coordinate payloads are deleted immediately on explicit Stop/completion or purged with `trips` 24 hours after `expires`.
- **Keychain & file protection:** Native buffer uses `completeFileProtectionUntilFirstUserAuthentication`; session upload credential uses `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` (removed on Stop/Expiry/401).
- **Minimal permission posture:** Request `WhenInUse` only (with explicit plain-language consent before **Continue in Google Maps**). If user denies or chooses Approximate, allow destination-search manual entry and keep the app usable cleanly without nagging loops.
- **Battery guardrails:** `50 m` default distance filter (adaptive `25 m` near boarding/transfers, `100 m` on-train/stationary), coalesced batch uploads (`>= 20–30 s`), no polling `setInterval` in background, hard session timeout at `trip.expires` (max 120 minutes).
- **Zero Google cost:** Monitoring ticks, observation ingestion, and rider tracking never invoke Google Places or Google Routes; `backend/usage.py` caps remain `200 / 50 / 30`.

---

## 10. Regression and Native Build Strategy

1. **Preserve baseline tests:** Keep all 14 backend, 216 algorithm, 122 data, 5 mobile, 14 contract fixture, and Swift `DemoTripStore` tests passing at every slice. Never modify `october-2026-profiles-full-train.json.gz`, `november-all-forecast-boarding*`, or `november-recorded-boarding*`.
2. **Reconcile stale `mobile/ios/` workspace cleanly:**
   - Do **not** edit generated `mobile/ios/` files directly (`mobile/AGENTS.md` CNG rule).
   - Express all native changes (`TripLocation` Swift module, `with-trip-location.js` plugin, `expo-location` `isIosBackgroundLocationEnabled: true` + `locationWhenInUsePermission`, `STAYORSWITCH_LOCAL_PILOT` conditional ATS/local-network keys) inside `mobile/app.json`, `mobile/app.config.js`, `mobile/plugins/`, and `mobile/modules/`.
   - Regenerate cleanly via:
     ```sh
     cd mobile
     env EXPO_PUBLIC_STAYORSWITCH_API_URL=https://<tailscale-host> npx expo prebuild --platform ios --clean
     ```
   - Verify generated `mobile/ios/Podfile.lock` includes `ExpoLocation`, `ExpoCrypto`, `ExpoSplashScreen`, `ExpoNotifications`, `ExpoSecureStore`, `DemoDecisions`, and `TripLocation`; verify `Info.plist` contains `NSLocationWhenInUseUsageDescription`, `UIBackgroundModes` (`location`), and **no** `NSLocationAlwaysAndWhenInUseUsageDescription`; verify `RecommendationContent` extension target + `DemoDecisions` hooks remain intact; verify `swiftc` native tests for both `DemoDecisions` and `TripLocation` pass; verify `npm run bundle:ios` + signed `Release` build in Xcode 27.2.

---

## 11. Physical-Device Verification Requirements

| Check Category | Can Run Remotely / Simulator / Non-NYC? | Requires Physical iPhone (Anywhere)? | Requires Physical NYC Subway Journey? |
|---|---|---|---|
| Python `algo`/`data`/`backend` + 10-step underground-gap & 20 edge-case tests | Yes | No | No |
| Swift `DemoTripStore` & `TripLocationStore` `swiftc` tests | Yes (Mac) | No | No |
| Expo lint, TypeScript, contract codegen, JS bundle export | Yes | No | No |
| Simulator `GPX` route replay (`xcrun simctl location`) into `TripLocation` | Yes (foreground & backgrounded simulator) | No | No |
| Regenerated `mobile/ios` Release build, `WhenInUse` consent, blue background pill while Google Maps is foregrounded, locked-screen upload, permission revocation, force-quit recovery | No | **Yes** | No (can verify with stationary/walk/drive outdoors anywhere) |
| Tailscale Serve cellular API auth, trip restoration, Stop monitoring | No | **Yes** | No |
| Offline Times Square rich notification (`Stay on N` / `Switch to 7`) regression | Partial (simulator) | **Yes** (final confirmation) | No |
| Real underground GPS tunnel drop → Queensboro/59 St emergence → MTA GTFS-RT live `N`/`7` train-hypothesis resolution | Replay only | No | **Yes (defer if outside NYC)** |

---

## 12. Remaining Milestone 3A / 3B Manual Actions

Before or alongside Milestone 4A slice verification on device:

1. **Stop existing LAN pilot process:** Stop `PID 59279` (`backend.local_pilot --host 100.110.158.152`).
2. **Start loopback pilot + private Tailscale Serve:**
   ```sh
   PYTHONPATH=algo:. .venv311/bin/python -m backend.local_pilot --behind-tailscale --port 8444
   tailscale serve --bg http://127.0.0.1:8444
   tailscale serve status
   ```
   *(Keep Tailscale Funnel strictly disabled; approve private HTTPS in Tailscale admin console if prompted; verify Mac egress IP matches Google Cloud API key IP allowlist.)*
3. **Regenerate & build signed Release for Tailscale URL:** Run `npx expo prebuild --platform ios --clean` in `mobile/` with `STAYORSWITCH_LOCAL_PILOT` unset and `EXPO_PUBLIC_STAYORSWITCH_API_URL=https://<tailscale-hostname>`, set Personal Team on both `StayOrSwitch` and `RecommendationContent` targets in Xcode, and install `Release` onto the iPhone.
4. **Physical cellular & 3A closeout checks on iPhone (Wi-Fi OFF, Tailscale connected):**
   - Open `https://<tailscale-hostname>/health` in Safari → HTTP 200.
   - Launch StayOrSwitch (reusing existing Keychain pilot code), verify search/route preview (`Preview saved`) or current-location trip, verify `Checking transit conditions` → `Waiting for rider evidence` after 60s, reopen app and confirm restoration, tap **Stop monitoring** and confirm server deletion.
   - Run `sqlite3 -readonly backend/local/trips.sqlite3 'SELECT json_extract(body, "$.reason"), count(*) FROM shadow_traces GROUP BY 1;'` and confirm zero unexpected Google calls during monitoring ticks.
   - Re-verify offline Times Square rich notification regression (Airplane Mode + Wi-Fi off).

---

## 13. Milestone 4B Interface

Milestone 4A exposes `inferred_state` (`InferredJourneyState`) inside `TripState` and `shadow_traces` as the clean boundary for Milestone 4B's remaining-journey comparison:

```python
class TrainHypothesisSummary(Wire):
    canonical_id: str
    trip_id: str | None
    feed_id: str
    line: str
    direction: Literal["N", "S"] | None
    on_intended_route: bool
    shared_track_alternative: bool
    boarding_stop_id: str
    feasible_stop_indices: tuple[int, int]  # [min_idx, max_idx] in ordered_stops
    ordered_stops: list[str]
    earliest_next_arrival_at: str | None
    latest_next_arrival_at: str | None
    feed_disappeared: bool = False

class ReachableStationEstimate(Wire):
    stop_id: str
    station_family_id: str
    min_arrival_at: str | None
    max_arrival_at: str | None
    supporting_hypothesis_ids: list[str]

class InferredJourneyState(Wire):
    physical_state: Literal[
        "CONFIRMED_ORIGIN", "APPROACHING_STATION", "WAITING_PLATFORM",
        "BOARDING_UNCERTAIN", "POSSIBLY_RIDING", "RIDING_CONFIRMED",
        "APPROACHING_TRANSFER", "TRANSFERRING", "UNKNOWN_OR_DIVERGED", "ENDED"
    ]
    occupancy_confidence: Literal["NONE", "AMBIGUOUS", "CONFIRMED_TRAIN", "OFF_PLAN"]
    plausible_trains: list[TrainHypothesisSummary]
    still_waiting_plausible: bool
    off_plan_plausible: bool
    direction: Literal["N", "S"] | None
    service_pattern_stops: list[str]
    reachable_upcoming_stations: list[ReachableStationEstimate]
    rider_observed_at: str | None
    transit_evidence_at: str | None
    evidence_expires_at: str | None
    destination_id: str
    intended_route_id: str
    route_version: int
    abstention_reasons: list[str]
```

*(Note: Milestone 4A populates `InferredJourneyState` accurately while keeping Milestone 4B remaining-journey ETA comparison and on-train Switch scoring unimplemented/paused.)*

---

## 14. Prioritized Implementation Slices

1. **Slice 0 — Git Checkpoint (Approval Required):** Preserve Milestone 3A on `milestone-3a` commit; branch `milestone-4a`.
2. **Slice 1 — Milestone 3A/3B Clean Rebuild & Tailscale Closeout:** Regenerate `mobile/ios/`, configure private Tailscale Serve, verify 3A/3B device checks. *(Can proceed in parallel with Slice 2 once Slice 0 commits.)*
3. **Slice 2 — Algorithm First (`rider_tracker.py` + 21 Acceptance Tests):** Build `algo/stayorswitch/rider_tracker.py` and `algo/tests/test_rider_tracker.py` starting with the 10-step underground-gap test + 20 edge-case tests; run full `algo/tests` + `data/tests`.
4. **Slice 3 — Backend Contracts, Feed Ring Buffer, & Observation Ingestion:** Update `backend/contracts.py`, `backend/store.py`, `backend/feeds.py`, `backend/monitor.py`, `backend/api.py`, export `openapi-v2.json` + TS types, and run `backend/tests` + `validate_contract.py`.
5. **Slice 4 — Native iOS `TripLocation` Module & Config Plugin:** Implement `mobile/modules/trip-location/` + `plugins/with-trip-location.js` + `swiftc` tests; update `app.json` / `app.config.js` and verify `npx expo prebuild --platform ios --clean` + Release Xcode build.
6. **Slice 5 — Consumer UI Consent, Observation Sync, & Optional Confirmation:** Wire `live-journey.tsx` + `api.ts` (explicit consent, foreground session start, background status, stop/expiry/revocation handling, optional in-app boarding confirmation), keeping `DemoHome` isolated. Run `npm run typecheck && npm run lint && npm test`.
7. **Slice 6 — Device Verification:** Verify Release on physical iPhone (WhenInUse + blue pill in Maps, lock-screen upload, offline buffer recovery, stop/purge, offline demo regression); mark NYC underground subway test pending if outside NYC.

---

## 15. Dependencies, Assumptions, and Genuine Blockers

- **External dependencies:** Zero new third-party paid services, zero new Python packages, zero Apple Developer Program purchases required (`WhenInUse` + `CLBackgroundActivitySession` + `UIBackgroundModes: location` + `DemoDecisions` local notifications work under Personal Team provisioning; remote APNs remains disabled). No `expo-task-manager` required because `TripLocation` is a lightweight native Swift module matching `DemoDecisions`.
- **Key assumptions:**
  - Personal Team 7-day provisioning remains acceptable during Milestone 4A (re-signed locally in Xcode as documented in [mobile/README.md](file:///Users/rahul/Documents/Cornell%20Tech/StayOrSwitch/mobile/README.md#L58-L59)).
  - Subway tunnels generally break both GPS and cellular until station emergence or Wi-Fi/cellular handoff; therefore, client-side durable buffering + conservative server-side ambiguity retention are primary design pillars.
- **Genuine blockers:**
  - **Approval to create the Git checkpoint commit (Slice 0)** is required before any workspace edits.
  - **Physical Mac + iPhone interaction** is required to stop LAN `PID 59279`, enable Tailscale Serve, sign in Xcode, and run physical-device cellular/location tests.
  - **NYC subway presence** is a real-world blocker only for live NYC commuter ride acceptance (does not block Slices 0–5 or non-NYC physical verification).

---

## Verification Plan Summary

### Automated Checks (Must All Pass After Implementation)
```sh
PYTHONPATH=algo:. .venv311/bin/python -m unittest discover -s algo/tests
PYTHONPATH=algo:. .venv311/bin/python -m unittest discover -s data/tests
PYTHONPATH=algo:. .venv311/bin/python -m unittest discover -s backend/tests -v
PYTHONPATH=algo:. .venv311/bin/python algo/scripts/validate_contract.py --self-test
PYTHONPATH=algo:. .venv311/bin/python -m backend.export_contract | diff -u algo/contracts/openapi-v2.json -
swiftc mobile/modules/demo-decisions/ios/DemoTripStore.swift mobile/modules/demo-decisions/tests/main.swift -o /tmp/stayorswitch-native-tests && /tmp/stayorswitch-native-tests && rm -f /tmp/stayorswitch-native-tests
swiftc mobile/modules/trip-location/ios/TripLocationStore.swift mobile/modules/trip-location/tests/main.swift -o /tmp/stayorswitch-location-tests && /tmp/stayorswitch-location-tests && rm -f /tmp/stayorswitch-location-tests
cd mobile && npm run typecheck && npm run lint && npm test
```

### Manual Device Checks
- Milestone 3A/3B Tailscale cellular closeout (Safari `/health`, auth, restoration, Stop monitoring, zero routine Google calls).
- Milestone 4A physical iPhone Release build: WhenInUse prompt + consent UI, blue indicator while Google Maps is foregrounded, locked-screen/offline observation buffering & recovery upload, permission revocation handling, Stop/expiry buffer purge, and offline Times Square rich notification regression.
