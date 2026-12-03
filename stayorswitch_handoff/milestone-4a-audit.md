# Independent Milestone 4A audit

The audit started on local branch `milestone-4a` at `f7af461`. The Milestone 3A checkpoint is `85401c4`. The model and November reports are the frozen research baseline.

## Findings and corrections

| Severity | Finding | Correction |
| --- | --- | --- |
| High | Platform confirmation followed by street-level GPS progress could establish physical boarding and identify a singleton as the occupied train. GPS near an interchange could assert a transfer. Forecast timing also eliminated plausible trains. | Require an explicit rider report for line-level boarding. Preserve exact train identity as unknown. GPS progress supports a possible phase. Retain forecast-only alternatives and distinguish directional platforms. |
| High | A live checkpoint replayed old frames with state learned later. The tracker admitted receipts up to 15 seconds after cutoff and could renew freshness using old or low-quality observations. | Fence live processing at the actual cutoff and advance forward from the checkpoint. Keep late observations out of current live state and support a separate explicit reconstruction. Keep usable rider evidence and transit source and acquisition times separate. Flag missing history after restart. |
| High | Observation ingest mutated in-memory state before SQLite commit, prolonged pre-boarding evidence, and accepted additional coordinates after revocation. Stop wrote lifecycle and deletion in separate transactions. Unbounded reads preceded the request size check for chunked bodies. | Apply revision only after commit, leave pre-boarding evidence untouched, revoke and purge in one transaction, enforce explicit upload consent, and limit streaming request bytes. Stop, completion, expiry, and supersession scrub retained observation rows. |
| High | Swift UUID strings and server UUID acknowledgments can differ in case. A successfully accepted batch could stay buffered and upload in a loop. | Compare acknowledgment identities case-insensitively and test mixed-case acceptance, duplicate, and rejection cleanup. |
| High | A cold launch or empty active queue cleared the Keychain item required for offline Stop. Old location or upload callbacks could affect a new session. The single upload file could be deleted by an old completion. | Scope credentials to trips and keep the pending-stop credential until reconciliation. Fence location callbacks to the active Core Location manager and fresh trip start. Restore background tasks, isolate upload files and completions, and clean up orphan files. |
| Medium | Consent could carry across route changes. Native start failure could still leave a server trip and open Maps as though tracking had begun. | Scope consent to the selected candidate. On a start failure request server stop, surface the failure, and offer Maps without monitoring. |
| Medium | Skipped stops appeared reachable, stale/disappeared train bounds could look usable, and the reported position range could overrun a changed stop list. | Exclude skipped and no-data calls, mark unusable bounds unknown, and constrain position to the current hypothesis timeline. Per-train evidence timestamps and a per-position reachability indicator are available to a consumer. |

## Acceptance coverage

| Plan scenario | Automated assertion and limits |
| --- | --- |
| Station proximity and wrong platform | GPS near the station cannot assert platform occupancy. A report for the opposite directional stop is insufficient. |
| Parallel road, singleton, and transfer proximity | Consecutive station fixes, even after a platform report, keep physical boarding unproven. A rider report identifies a line/direction state without an exact run. Interchange proximity cannot establish a transfer. |
| Missed departures, express/local, skipped calls, reroutes, wrong direction | Recent matching vehicle evidence plus a still-at-origin fix supports a missed departure. Timing forecasts alone do not remove a run. Express bypass and skipped-call behavior have fixtures. Off-corridor and reverse progress flag divergence. Actual rerouted services still need field evidence. |
| Identity, midnight, missing/stale feed, broad set, tunnel gaps | Run tests exercise distinct start identities, a service-date rollover, incomplete feeds, absent runs through a tunnel gap and an eight-train set. Backend restart flags the missing archive. |
| Delayed and out-of-order data, future inputs and cutoff | Replays are deterministic across order and duplicates. A future receipt, future frame, or later checkpoint cannot affect an earlier live decision. Buffered data can be supplied to the separate reconstruction. |
| Ownership, explicit consent, duplicates, conflict, size, and commit failure | API tests cover unauthorized or different owner, semantic per-event rejects, digest conflicts, a chunked oversized request, and rollback after INSERT before revision commit. Malformed request schema returns 422 for the request. |
| Stop, supersession, concurrent processing and permission | Tests cover prior revision fencing, stop and supersession during work, late post-revocation rejection, and coordinate purge. Native store tests cover old trip/version/start-time messages and per-upload file isolation. |
| Auth revocation, expiry, overflow, and offline Stop | A revoked bearer receives 401. Expired sessions purge stored observations. The Swift store tests cover overflow, protection-ready file handling, durable stop, drop-on-expiry and encrypted-at-rest Keychain configuration is covered by code inspection. Full system delivery requires device checks. |
| Cold launch, Maps foreground, lock screen, signal loss | Native compilation and store behavior provide partial coverage. Task restoration after iOS suspension or termination and actual background continuity require physical testing. A user force-quit ends collection. Foreground reopening can reconcile and resume a still-active consented trip. |
| Offline local notification | The demo is a separate native path. Repeat expanded Stay and Switch, lock-screen behavior, and cold launch on the signed device. |

## Milestone 4B readiness

The interface is suitable for conservative shadow integration. It represents separate line-level boarding and compatible-run identity, bounded observation and acquisition timestamps, per-hypothesis stop intervals, missed/waiting/off-plan alternatives, and reasons to abstain. Missing identity and timing are explicit. A station reachable on one train is not guaranteed across rider states.

Production transfer feasibility still requires field-validated uncertainty bounds, direction and actual station handling, later-leg modeling, transfer walks, and better independent evidence for occupied-train discrimination. The current forecast intervals are heuristic. Broad, off-plan, and unobserved-train possibilities must remain in the feasible set for any future evaluator.

## Verified results

- Passed 227 algorithm, 122 data, 19 backend, and 6 mobile tests, plus both
  native Swift store suites, 14 contract fixtures, and 17 invalid contract
  mutations. OpenAPI parity, TypeScript, lint, iOS bundle export, and the
  simulator Release build passed.
- The offline simulator Release displayed and expanded a newly scheduled
  notification and recorded native Stay with Times Square preserved. The
  existing simulator demo-state fixture bypassed the ad-hoc Keychain migration
  limitation. A clean physical cold launch and actual Maps Switch remain in
  the device checklist.
- The signed arm64 Release installed and launched on the physical iPhone.
  Inspection verified the private API URL, native TripLocation, When In Use
  location purpose, location background mode, branding, and the rich
  notification extension. Its bundle excluded the configured credentials.
- The audited phone app authenticated using the saved Keychain credential.
  From the Mac, both loopback and private HTTPS returned health 200, session
  401 without the bearer, and session 200 with it. Serve was tailnet-only,
  with no public Funnel route. The owner previously confirmed cellular
  Safari health. The phone's network mode during app authentication was
  not independently observed.
- Google successes were unchanged at 31 Autocomplete, 21 Place Details,
  and 21 Routes. Rolling limits were 200, 50, and 30 respectively. The audit
  used no paid infrastructure or live provider calls.

## Remaining physical checks

Use the signed build and the private cellular procedure in [the mobile runbook](../mobile/README.md). Record native behavior separately from NYC field evidence. Real subway acceptance still needs supervised shared-track/local-express rides, tunnel gaps, actual departure and alighting observations, and independently verified interchange paths.
