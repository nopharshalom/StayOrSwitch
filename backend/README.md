# StayOrSwitch service

Use Python 3.13 with working SSL and LZMA. Run these commands at the repository root.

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

The service starts in shadow mode. Real candidate requests require a server-side `GOOGLE_ROUTES_API_KEY`. Use an approved key, account quota, attribution review and consent before enabling provider traffic. Candidate contents are held in memory for up to five minutes, and after a service restart riders must choose fresh candidates. An origin confirmation supports assessment for 60 seconds. Waiting at a matched platform supports assessment for up to 90 seconds and ends earlier if the reference train could already have been boarded. Other platforms require another verified candidate set. Trip records can be consulted and stopped following a restart, even if live assessment has paused.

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

The destination-first client registers a single pre-boarding shadow evaluation.
Inspect `GET /v2/trips/{trip_id}` promptly using the same pilot credential. The
60-second departure state window bounds result visibility. The evaluation separates
raw and adjusted ETA, historical endpoint support, advice, and hypothetical
notification eligibility. A manual origin produces a preview record and does not
supersede a current-location trip. When staging is unavailable, use the independent
Times Square demo in the app.
