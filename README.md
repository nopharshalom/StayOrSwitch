# Stay/Switch

<p align="center"><img src="screens/02-swipe-alert.png" width="300" alt="Stay/Switch alert card over Google Maps, recommending the 7 at Queensboro Plaza"></p>

A background **decision companion** for NYC subway commuters. It runs alongside Google Maps, so it isn't another navigation app. It watches your usual route, and when a disruption hits, it answers one question: **stay on your train, or switch?**

## November experiment

[Read the two-corridor results](algo/reports/november-all-forecast-boarding-any-saving.md) or [inspect the 595 recommendations and their train traces](algo/reports/november-all-forecast-boarding.json).

| When the model recommended Switch | Issued | Classifiable | Faster than Stay | Mean minutes saved per classifiable Switch |
|---|---:|---:|---:|---:|
| Grand Central → Borough Hall | 152 | 113 | 70 (61.9%) | 2.63 |
| Court Square → Times Square | 31 | 18 | 14 (77.8%) | 12.06–12.10 |

The model used October 1–31, 2026. The replay covers 13 November weekdays and assumes passengers catch the first compatible train forecast to depart after they reach the platform. Arrival evidence comes from historical MTA records. The full table includes Stay recommendations, slower journeys, ties and missing outcomes. The corridors were selected after an earlier comparison.

The boarding assumption matters for Court Square. Among nine Switch recommendations classifiable under both methods, seven saved time using forecast departures and three saved time using recorded departures. See the [matched-checkpoint comparison](algo/reports/november-recorded-boarding.md#switch-outcomes-on-the-same-checkpoints).

### Reproduce the result

Run from the repository root with Python 3.9 or later.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r algo/requirements-live-lock.txt
.venv/bin/python algo/scripts/evaluate_all_forecast_boarding.py
```

The command uses bundled evidence, works offline after dependency installation, and regenerates both linked results. The [algorithm handoff](algo/README.md) describes how to make a new recommendation. The [data guide](data/README.md) identifies the model, inputs and supporting weekday ETA statistics.

## How it works

1. **Monitor.** It follows your saved commute in the background using public MTA real-time feeds.
2. **Compare.** When there's a disruption, it estimates your arrival time two ways: staying on your current line, or taking the best alternative.
3. **Decide.** It notifies you only when switching *clearly* beats staying. You get one useful alert, never a stream of updates.
4. **Explain.** The alert gives the recommendation, the reason (for example, "signal problem on the N"), the time you'd save, and how confident the estimate is.
5. **You choose.** Swipe right to switch or left to stay. Either way, you won't get more alerts for that delay.

## Who it's for

Recurring NYC commuters with familiar routes and real alternatives. The starting scope is one corridor and a pilot cohort, with a goal of the first 100 users.

## Prototype

- [Flow A: alert over the live map](https://www.figma.com/proto/APPnke6Vdqi41XHgNe8eIh/Untitled?node-id=11-3&starting-point-node-id=11%3A3&scaling=scale-down)
- [Flow B: alert on the home screen](https://www.figma.com/proto/APPnke6Vdqi41XHgNe8eIh/Untitled?node-id=11-541&starting-point-node-id=11%3A541&scaling=scale-down)
- [`index.html`](index.html) embeds both flows on one page.

### Flow, step by step

| 1. Riding | 2. Alert arrives | 3. Swipe right | 4. Switch! |
|---|---|---|---|
| <img src="screens/01-riding.png" width="190" alt="Riding the N in Google Maps"> | <img src="screens/02-swipe-alert.png" width="190" alt="Stay/Switch alert card over the map"> | <img src="screens/03-swipe-right-switch.png" width="190" alt="Card swiped right with SWITCH stamp"> | <img src="screens/04-flash-switch.png" width="190" alt="Switch decision screen"> |

| 5. Or swipe left | 6. Stay! | 7. Back to the trip |
|---|---|---|
| <img src="screens/05-swipe-left-stay.png" width="190" alt="Card swiped left with STAY stamp"> | <img src="screens/06-flash-stay.png" width="190" alt="Stay decision screen"> | <img src="screens/07-staying-on-n.png" width="190" alt="Map showing Staying on the N"> |

## iOS application and service

The [native app](mobile/README.md) runs on iOS and Android and includes an offline Product Studio demo. The
[Python service](backend/README.md) connects the boarding-safe model to
pre-boarding trip sessions and starts in shadow mode. The November reports
above remain the historical evaluation for the frozen policy.

## Android build

The same app runs on Android. A Kotlin host in
`mobile/modules/demo-decisions/android` stores the demo trip, schedules the
alert, posts the blue Stay/Switch notification and opens Google Maps.

1. Install Node.js LTS and Android Studio with the Android SDK, platform tools
   and an emulator image. Use Android Studio's bundled JDK as `JAVA_HOME` and
   set `ANDROID_HOME` to the SDK.
2. From `mobile`, install and check the app:

   ```sh
   npm ci
   npm run typecheck
   npm run lint
   npm test
   ```

3. Build and install a release build on a running emulator or a USB-connected
   phone:

   ```sh
   npx expo run:android --variant release
   ```

   To build only the APK, run `npx expo prebuild --platform android`, then
   `./gradlew assembleRelease` in `mobile/android`. The APK is written to
   `android/app/build/outputs/apk/release/app-release.apk`. Add
   `-PreactNativeArchitectures=arm64-v8a` (phones) or `x86_64` (emulator) for a
   much faster build. Install it with `adb -s <device> install -r <apk>`.

Without Android Studio, `npx eas-cli@latest build --platform android --profile demo`
builds an installable APK in the cloud (requires an Expo account).

On Windows, the native build can exceed the 260-character path limit. Enable
long paths, use SDK CMake 4.1.2 or later, and build from a short folder such
as `C:\sos`. See [the Android section of the app README](mobile/README.md#run-the-offline-demo-on-android)
for the exact steps, the demo walkthrough and the exact-alarm setting Android
14+ needs for an on-time alert.
