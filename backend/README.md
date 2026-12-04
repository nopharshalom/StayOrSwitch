# StayOrSwitch service

Use Python 3.13 (in this checkout installed under `.venv311`; `.venv` contains Python 3.15) with working SSL and LZMA. Run these commands at the repository root.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
export PYTHONPATH=algo:.
.venv/bin/python -m unittest discover -s algo/tests
.venv/bin/python -m unittest discover -s data/tests
.venv/bin/python -m unittest discover -s backend/tests
.venv/bin/python algo/scripts/validate_contract.py --self-test
.venv/bin/python -m uvicorn backend.apns:create --factory --host 127.0.0.1 --port 8000
```

Health and OpenAPI are available locally. All trip, candidate, device and evaluation routes require a Bearer credential. Provision a distinct random credential per pilot installation in the comma-separated `STAYORSWITCH_TOKENS` setting. The SQLite file defaults to `backend/local/trips.sqlite3`. Run a single application process. Put it behind TLS for device use, disable request-body logging, and restrict provider budget and egress by account configuration.

The service starts in shadow mode. Real candidate requests require a server-side `GOOGLE_ROUTES_API_KEY`. Use an approved key, account quota, attribution review and consent before enabling provider traffic. Candidate contents are held in memory for up to five minutes. After restart, a continuous session resumes tracking the relevant feeds and needs fresh candidates to resume ETA comparison. An origin confirmation supports assessment for 60 seconds. Waiting at a matched platform supports assessment for up to 90 seconds and ends earlier if the reference train could already have been boarded. Other platforms require another verified candidate set. Trip records can be consulted and stopped following a restart, even if live assessment has paused.

Rider-facing actions require `STAYORSWITCH_RIDER_ADVICE=true`. Visible pushes additionally require `STAYORSWITCH_PUSH_ENABLED=true`, `APNS_TEAM_ID`, `APNS_KEY_ID`, `APNS_KEY_PATH` and `APNS_BUNDLE_ID`. The transport uses sandbox APNs by default. Set `APNS_PRODUCTION=true` only for a build with the matching entitlement. The server records the incident reservation before attempting dispatch. An uncertain transport outcome favors suppressing a potential duplicate. A worker restart discards in-memory pending delivery along with the transient candidate set. Stop a staging rollout by disabling both flags and restarting the service.

`/v1/evaluate` uses existing baseline logic and verified static/live cache inputs. The v2 service uses the October model and preserves raw and modeled evidence for policy decisions. Shadow evaluation of the one-transfer challenger is available as `predict_transfer_pairs` for fixed inputs. Promote it only after a prospective comparison. On-train state currently suspends advice.

To refresh client types, run:

```sh
PYTHONPATH=algo:. .venv/bin/python -m backend.export_contract > algo/contracts/openapi-v2.json
cd mobile
npm run contracts
```

The two historical report scripts write their output files. Run them in an isolated checkout and compare to the tracked reports before proposing any change in historical interpretation.

## Milestone 2 pilot

1. In Google Cloud Console, select the existing authorized project. Check **Billing**
   and **APIs & Services → Enabled APIs & services**. After budget approval,
   enable **Places API (New)** and verify **Routes API** is enabled.
2. Under **Credentials**, use server keys restricted to the relevant API and the
   backend's public egress IP. Check an existing Routes key with the project owner
   before replacing it. Set method quotas under **Quotas & System Limits** and a
   billing budget alert. The alert does not cap spending.
3. Provide `GOOGLE_PLACES_API_KEY`, `GOOGLE_ROUTES_API_KEY` and
   `STAYORSWITCH_TOKENS` in the server process environment through your local secret
   configuration. Keep `STAYORSWITCH_RIDER_ADVICE` and `STAYORSWITCH_PUSH_ENABLED`
   unset. The API process does not automatically source a dotenv file.
4. Run the service behind trusted HTTPS on a network the phone can reach.
   Configure the Release build with the URL only. Use an individual pilot
   access code on the phone.

The destination-first client opts into continuous shadow monitoring for current-location trips. Manual origins keep a single hypothetical evaluation.
Inspect `GET /v2/trips/{trip_id}` promptly using the same pilot credential. The
60-second departure state window bounds result visibility. The evaluation separates
raw and adjusted ETA, historical endpoint support, advice, and hypothetical
notification eligibility. A manual origin produces a preview record and does not
supersede a current-location trip. When staging is unavailable, use the independent
Times Square demo in the app.

### Local HTTPS acceptance

Keep the two Google keys and generated pilot access code in
`backend/local/pilot/server.env`, with mode 600. Only the server reads it.
The local launcher requires `server.pem` and `server.key` in the same ignored
directory. The server certificate must include the Mac's reachable address as
an IP subject alternative name and chain to the local CA. Transfer the public
CA certificate only to the test phone. On iOS install its profile, then enable
trust under **Settings → General → About → Certificate Trust Settings**.

From the root, using the Python environment with the service dependencies:

```sh
PYTHONPATH=algo:. .venv/bin/python -m backend.local_pilot --host MAC_LAN_IP
PYTHONPATH=algo:. .venv/bin/python -m backend.pilot_smoke https://MAC_LAN_IP:8443
```

Use `--offline-check` on the server for TLS and authentication checks with both
Google integrations disabled. The smoke command makes at most one Autocomplete,
one Place Details, and one Compute Routes call. It registers a hypothetical
departure and checks the same Stay route through evaluation.

Google HTTP attempts are counted in SQLite across restarts. The rolling
24-hour defaults are 200 autocomplete, 50 details, and 30 routes. Override
using `STAYORSWITCH_AUTOCOMPLETE_DAILY_CAP`, `STAYORSWITCH_DETAILS_DAILY_CAP`,
and `STAYORSWITCH_ROUTES_DAILY_CAP` in the server process environment.
Zero disables that operation. Each attempt reserves capacity before the call.
There are no automatic Google retries, and background evaluation fetches MTA
evidence only. Use Cloud Billing for billed SKU counts. The local ledger
counts attempted outbound calls, including failures.

```sh
sqlite3 backend/local/trips.sqlite3 \
  'SELECT operation, outcome, count(*) FROM google_usage GROUP BY operation, outcome;'
```

For a LAN Release build, set `STAYORSWITCH_LOCAL_PILOT=1` during Expo prebuild
and `EXPO_PUBLIC_STAYORSWITCH_API_URL=https://MAC_LAN_IP:8443` during bundling.
Allow local-network access on the phone and enter the pilot code in the app.
Keep the phone and Mac on a network that allows peer connections. Remove the
pilot CA profile from the phone when local testing ends.


### Milestone 3A shadow monitoring

The service independently schedules active journeys. A local SQLite migration
adds trace storage without changing legacy trip records. The monitor shares
feed acquisition, uses observation revisions to fence in-flight work, and
never calls Google Routes on a routine tick. Candidate selection remains
limited to five minutes. Trips can be registered for 30–120 minutes, but the
origin and platform evidence windows remain 60 and 90 seconds respectively.
After restart the backend restores the trip and feed subscriptions. Full ETA
scoring needs fresh itinerary and walking context. Google itinerary content is
transient, so recovery can legitimately show limited or paused monitoring.

The local seven-day trace ledger retains raw and corrected ETA, coverage,
abstentions, hypothetical eligibility and policy challengers. To inspect it
without displaying trip IDs or locations:

```sh
sqlite3 backend/local/trips.sqlite3 'SELECT json_extract(body, "$.reason"), count(*) FROM shadow_traces GROUP BY 1;'
```

### Private cellular testing from the Mac

1. Install Tailscale on the Mac and iPhone and authorize both on your private
   tailnet. Restrict access to your testing identity and devices. Use Serve,
   which operates inside the tailnet, and keep Funnel disabled.
2. Keep the Mac plugged in, awake, and connected. Start the backend on loopback
   and let Serve terminate HTTPS. Keep the existing credentials in
   `backend/local/pilot/server.env`.

   ```sh
   PYTHONPATH=algo:. .venv311/bin/python -m backend.local_pilot --behind-tailscale --port 8444
   tailscale serve --bg http://127.0.0.1:8444
   tailscale serve status
   ```

3. If prompted by Serve, approve private HTTPS in the Tailscale admin console.
   Copy the reported HTTPS hostname into
   `EXPO_PUBLIC_STAYORSWITCH_API_URL` for a new signed Release. Leave
   `STAYORSWITCH_LOCAL_PILOT` unset for this endpoint. Keep the existing
   pilot credential in Keychain.
4. On the iPhone, turn off Wi-Fi with Tailscale connected. In Safari verify
   the hostname's `/health` first (`{"status":"ok"}` verified on
   `https://rahuls-macbook-pro.tailaea7ff.ts.net`). Authenticated app access,
   current-location trip restoration across app reopen, **Stop monitoring**,
   and the offline demo still require separate physical-device verification.
5. Run only one pilot process per database. Shut down the old LAN process
   before switching the phone to the Tailscale service. Verify Mac egress
   against the Google keys' allowlist before provider traffic, since
   Tailscale Serve does not change where the Mac's Google calls originate.

[Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) is
private to tailnet identities. Local HTTPS with the pilot CA is still
available for LAN development.

### Milestone 4A observation ingestion & tracker state

- `POST /v2/trips/{trip_id}/observations` ingests up to 100 `ObservationEvent`
  records per request (max 65,536 bytes), requires `monitoring_consent: true` on
  continuous trips, and returns per-event `accepted`, `duplicates`, and
  `rejected` (`permanent: true`) lists so malformed or wrong-version items are
  never retried indefinitely.
- `trip_observations` stores deduplicated events keyed by `(trip_id, event_id)`
  with payload digests (`CONFLICTING_DUPLICATE_EVENT` on mismatch) and
  server-assigned `received_at` timestamps distinct from device `observed_at`.
  Delayed observations do not advance live rider state. Explicit historical
  reconstruction uses its own output and cannot rewrite prior live advice.
- Stopping, superseding, completing, expiring, or revoking location permission
  purges captured positions. A revocation event can remain as a non-location
  marker until the trip is ended. The retention job also drops observations
  after 24 hours. Note that
  SQLite WAL deletion is logical until WAL pages are checkpointed/overwritten.
- `LiveEvidence` retains a bounded in-memory train-snapshot ring buffer (90
  minutes, max 120 deduplicated frames per feed group) for gap inference. On
  backend restart, `tracker_checkpoint` and `trip_observations` restore from
  SQLite while missing pre-restart historical feed frames are flagged explicitly
  (`HISTORICAL_SNAPSHOTS_UNAVAILABLE`) rather than filled from newer feeds.
- Raw GPS coordinates are excluded from `shadow_traces` and application logs.

### Milestone 4B remaining-journey shadow monitoring

The consented worker writes a versioned `remaining_journey` object to private
`shadow_traces`. Its normalized replay inputs, commit-time policy and
limitations are documented in the [4B research runbook](../stayorswitch_handoff/milestone-4b-research.md).
The legacy evaluation and outbox use the pre-boarding API. Routine ticks
share MTA feeds and consume zero Google requests. Existing rolling controls
remain 200 Autocomplete, 50 Places Details and 30 Routes.

### Controlled notification tests

Use the [Milestone 3C runbook](../stayorswitch_handoff/milestone-3c-runbook.md)
for encrypted registration, operator initiation, isolated migration and rollback.
The controlled outbox accepts only the approved synthetic session.
