# StayOrSwitch team handoff

## Current status

**Milestone 2 accepted.** The device owner signed off on the remaining physical-iPhone acceptance
checks, including manual-origin preview, saved commute, and the offline native
notification regressions. The Milestone 2 live pilot ran locally over authenticated HTTPS. A signed
iPhone Release was installed and the device owner verified a real
current-location journey to Times Square in Google Maps. The backend recorded
a real trip with an explicit Stay reference. Treat the device handoff and the
separate live-data shadow evaluations as distinct evidence.

- [Mobile build and testing](mobile/README.md)
- [Local backend, credentials, and usage limits](backend/README.md)
- [Boarding-safe algorithm and evidence](algo/docs/boarding-safe-handoff.md)
- [Frozen November replay](algo/reports/november-all-forecast-boarding-any-saving.md)

## Live data acceptance

The following NYC departures used a manually chosen origin near Queensboro
Plaza. Places Autocomplete (New), Place Details (New), Compute Routes, explicit
trip registration, and fresh MTA evidence completed. The origin was
hypothetical in every row. Times are estimates in minutes, rounded to one
decimal. They describe the confirmed Stay route.

| Destination and reference | Google plan | Raw MTA | Profile-mode ETA | Historical support and shadow disposition |
| --- | ---: | ---: | ---: | --- |
| Times Square via N | 18.9 | 31.0 | 33.2 | Two corrected endpoints. Four of five supplied routes were timed. One failed provider geometry. Switch estimated a 5.5-minute gain, with insufficient time for a notification. |
| Grand Central Terminal via 7 | 17.9 | 22.4 | 25.4 | Two corrected Stay endpoints. Both supplied routes were timed. Stay was recommended. |
| Roosevelt Island via M | 18.2 | 28.5 | 28.5 | Fresh train and alert feeds. Zero historically supported endpoints, so the profile-mode ETA was the raw forecast. The other itinerary fell outside the supported subway leg count. Monitor, with the comparison undetermined and no notification eligibility. |

Across the three reported evaluations, seven of nine supplied routes received
a usable time. All three Stay routes were timed, and two had supported
October corrections. The Roosevelt Island rerun completed after fixing
cached alert timestamps. An
earlier Times Square attempt also abstained because platform access walking
could not be established for the selected route. Routing now uses the
resolved endpoint coordinates consistently while retaining the original
destination identity. Geometry rejections and missing access walking remain
valid reasons to abstain. These observations establish live execution and
limited candidate coverage. They do not measure prospective prediction accuracy.

## Release checks

- Physical iPhone evidence covers trusted HTTPS, real destination search and
  routing, current-location origin, trip registration, and destination
  preservation in Maps. Google Maps chooses the displayed transit itinerary.
- When using a location outside NYC, choose **Change origin** and enter an NYC
  starting point. The app labels the route **Preview from** and registers a
  hypothetical departure. Saved commutes store a destination ID and a route
  pattern. Reopening a commute fetches fresh candidates for the selected origin.
- The signed Release contains the native rich notification extension. For
  the device regression, open **Try the Times Square demo**, hold the scheduled
  banner, check the rich card, and test **Stay on N** and **Switch to 7** on
  separate runs. Repeat the cold launch in Airplane Mode. Use **Run demo here**
  if Maps is unavailable offline.
- See the closeout verification notes below for what was exercised with a
  simulator fixture and what still needs direct device observation.

### Closeout verification

- The simulator used the current Release JavaScript bundle with a loopback
  fixture URL and the Release native notification extension. With the
  fixture backend stopped, the demo scheduled a real iOS notification and
  the expanded card visibly rendered the N and 7 badges, remaining times,
  and both native action buttons. Tapping the expanded Stay action wrote
  `STAY` to the native decision store and the demo returned to ready.
- The simulator's test app received HTTP 200 from the fixture service but
  could not persist the pilot code in Keychain. The authenticated on-phone
  current-location check passed on the signed build. Direct observation
  of the manual-origin and saved-commute screens was subsequently confirmed by the device owner. The manual preview registration path passed with live data. A
  controlled refresh also confirmed a saved service pattern remains stable
  when nearby origin coordinates change the candidate and route IDs.
- The native decision-store test passed. The device owner later accepted the outstanding offline and native action checks.
- Backend, mobile, and native regression tests passed. The active pilot
  rejected unauthorized session requests. The signed app files contained
  none of the exact configured secrets, and the local environment file,
  CA key, and SQLite ledger are Git-ignored.

## Pilot controls

Live rider advice and remote push are disabled. Keep Google credentials and
the pilot token in `backend/local/pilot/server.env`, and keep TLS signing keys
and the local SQLite database outside Git. The signed mobile bundle uses only
the backend URL. A phone needs the local CA certificate and the pilot code.

The durable rolling 24-hour defaults are 200 autocomplete, 50 details, and
30 routes attempts. The authenticated local acceptance client makes at most
one call per operation. MTA evidence collection does not invoke Google. Use the SQLite ledger for attempted requests and Cloud Billing for
billable SKU totals. The closeout rerun added one successful request per operation. A later
ledger snapshot showed 26 autocomplete, 19 details, and 19 routes HTTP
successes, including device testing. The expected SKUs are
Autocomplete Requests, Place Details Essentials, and Compute Routes Essentials.
Google lists 10,000 free monthly events for each, subject to the billing
account's other activity. [Google Maps pricing](https://developers.google.com/maps/billing-and-pricing/pricing)

## Milestone 3A shadow monitoring

The consumer current-location flow opts into continuous shadow monitoring.
The server restores active trip identity, state, freshness deadlines, and MTA
feed interests after restart. It keeps Google itinerary contents transient.
A restored trip can fetch and trace public evidence but pauses ETA comparison
when independent walking and route context are unavailable. Returning to
StayOrSwitch and confirming a fresh route supersedes the paused session.

The worker shares per-feed requests, conditionally commits by observation
revision and route version, and keeps live dispatch disabled on the local
pilot. Evidence expiry pauses scoring even when the trip remains registered.
The status and Stop control use the authenticated trip service when the app
is foregrounded.

### Milestone 3A verification

- Two controlled users shared one acquisition per feed group. The tests
  blocked one train feed, completed an unrelated acquisition, and verified
  that Stop, supersession, and an observation revision discarded in-flight
  results. Restart restored both trips and reacquired shared feed evidence.
- A separate lab run used fresh MTA data on December 3, 2026 at 12:26 p.m.
  New York time. Two hypothetical copies of Court Square to Times Square
  used one shared numbered-line request after prewarming the alert cache.
  Both Stay paths were timed at about 21.7 minutes raw and 20.6 minutes
  adjusted, with two supported October endpoints per route. The fixture
  supplied no alternative, so the advice was Monitor and hypothetical
  notification eligibility was false. The run recorded zero Google requests.
  These estimates use assumed walking and have no observed rider outcome.
  A longer lab run let the background scheduler fire across a feed interval.
  It recorded eight timing traces and two restart abstentions, with zero
  Google requests, while the MTA snapshot advanced.
- The loopback backend mode intended for Tailscale returned 200 for health,
  401 without a pilot credential, and 200 with one. Tailscale authorization
  and cellular verification require the device owner. The setup is in the
  backend guide.

- The corrected signed Release was installed and started on the physical
  iPhone. The local HTTPS pilot accepted authenticated requests. On the
  simulator, the current JavaScript bundle ran with the verified native
  build. A completed demo fixture bypassed the ad-hoc simulator's Keychain
  migration issue. A fresh offline notification visibly delivered and
  expanded, and the native store recorded Stay with Times Square preserved.
  Physical monitoring controls and cellular delivery still need device-owner
  verification. Live rider advice and remote notifications are disabled.

The frozen October model and November research evidence remain the evaluation
baseline.

## Milestone 4A rider-state tracking & Tailscale transition

- **Git checkpoint:** Complete Milestone 3A implementation was preserved on
  local branch `milestone-3a` (`85401c4`), leaving `main` untouched at
  `226e422`. Milestone 4A work is on branch `milestone-4a`.
- **Tailscale Serve status:** The current pilot is `backend.local_pilot --behind-tailscale --port 8444` listening on
  `http://127.0.0.1:8444` (`/health` 200, `/v2/session` 401 unauthenticated /
  200 authenticated). Private Tailscale Serve (`https://rahuls-macbook-pro.tailaea7ff.ts.net`,
  tailnet-only) is enabled and proxying `http://127.0.0.1:8444`. On the
  physical iPhone with Wi-Fi disabled and cellular data enabled, Safari verified
  `GET /health` returning `{"status":"ok"}`. Authenticated app connectivity,
  trip restoration, **Stop monitoring**, and the offline Times Square demo
  regression still need cellular and physical-device closeout.
- **Conservative rider-state tracker (`algo/stayorswitch/rider_tracker.py`):**
  Maintains plausible tracked trains, shared-track alternatives, `still_waiting`,
  `missed_departure`, and `off_plan_or_unknown` hypotheses. Distinguishes
  `NEAR_STATION` / `POSSIBLY_INSIDE_STATION` from verified `WAITING_PLATFORM`,
  separates `singleton_compatible_train_id` from `confirmed_train_id`, retains
  ambiguity across underground gaps and feed disappearance, enforces causal
  live-vs-reconstruction boundaries for delayed observations, and exposes the
  Milestone 4B `InferredJourneyState` interface.
- **Backend observation ingestion (`POST /v2/trips/{id}/observations`):**
  Enforces trip ownership, active lifecycle, explicit `monitoring_consent`,
  65,536-byte request ceiling, 100-event batch ceiling, `route_version`,
  per-event ACK/duplicate/permanent-rejection responses, transactional SQLite
  `trip_observations` storage with logical deletion on stop/supersession, and a
  bounded 90-minute deduplicated train-snapshot ring buffer (`LiveEvidence`).
- **Native iOS `TripLocation` & consumer UI:** Uses `WhenInUse` authorization
  with `UIBackgroundModes: ["location"]`, iOS 17+ `CLBackgroundActivitySession`
  started while foregrounded before opening Google Maps, protected durable file
  buffering (`.completeFileProtectionUntilFirstUserAuthentication`),
  `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` Keychain credential access,
  background `URLSession` batch uploads, offline immediate stop + pending-stop
  sync, local expiry enforcement, explicit trip-scoped monitoring consent (with
  non-monitored Maps fallback), and optional in-app boarding confirmation.
- **Verification boundary:** All automated Python (`algo`, `data`, `backend`),
  contract (`openapi-v2.json` + 14 fixtures), Swift (`DemoTripStore` +
  `TripLocationStore`), Expo lint/typecheck/tests, Release JS bundle,
  simulator Release build, and `generic/platform=iOS` arm64 compile checks
  passed using synthetic/controlled inputs. Signed device Release installation,
  cellular Tailscale acceptance, and live NYC subway rides remain physical
  verification steps (and do not validate real-world train-ID accuracy yet). Live
  rider advice and remote push remain disabled.


## Independent Milestone 4A audit

See the [audit findings and acceptance matrix](stayorswitch_handoff/milestone-4a-audit.md).
The tracker no longer treats forecast-only or street-level evidence as exact
occupancy. Late observations are retained for a separate reconstruction.
Revocation and ending a trip purge buffered observations, and native upload and
stop reconciliation are scoped to the associated trip. Live advice and APNs
remain off. The backend and mobile runbooks describe the remaining physical
checks. Field validation still needs actual NYC subway rides.

The signed audit Release started on the physical iPhone and reached the private
backend using the saved pilot credential. The unauthenticated session endpoint
returned 401 from the Mac. The on-device bearer check succeeded without a
provider request. The handset's cellular-only network mode during that request
was not independently confirmed.

## Milestone 4B on-train shadow work

The [approved plan](stayorswitch_handoff/milestone-4b-implementation-plan.md) and
[research handoff](stayorswitch_handoff/milestone-4b-research.md) cover evidence,
accepted test oracles, reproduction and NYC field procedure. The internal worker
retains conditional results for a fixed occupied-run hypothesis. The Court
Square–Borough Hall corridor requires measured platform walks and egress,
verified destination binding and stronger occupancy/progress evidence before
an actionable conclusion is possible. Keep the existing 4A handset closeout
and prospective thresholds as separate gates.

## Milestone 3C controlled notifications

The controlled notification service uses installation-bound authentication,
encrypted device tokens and an operator-initiated synthetic Times Square session.
The [operator runbook](stayorswitch_handoff/milestone-3c-runbook.md) covers fake
transport, isolated migration, rollback, and signed sandbox acceptance.
