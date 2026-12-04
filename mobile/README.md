# StayOrSwitch for iOS

Install the locked dependencies with `npm ci` in this directory. Use full Xcode 26.4 or later, an installed iOS Simulator runtime, and CocoaPods 1.16.2 or later. On Apple silicon with Homebrew, `brew install cocoapods` installs under `/opt/homebrew/bin`. Verify `command -v pod` and `pod --version` if an older system Ruby installation is also present.

## Run the offline Release build in the simulator

```sh
npm run typecheck
npm run lint
npm test
npm run bundle:ios
env -u EXPO_PUBLIC_STAYORSWITCH_API_URL -u STAYORSWITCH_APNS_ENVIRONMENT EXPO_NO_DOTENV=1 \
  npx expo run:ios --configuration Release --no-bundler
```

Search for **Times Square** on Home, select the result, and review the N route
from Astoria Blvd. **Continue in Google Maps** confirms the route and schedules
an iOS notification for about 10 seconds later when alerts are allowed. On a
simulator without Google Maps, choose **Run demo here** after the launch error
to exercise native alerts and decisions. For the fixture runner, build with
`EXPO_PUBLIC_STAYORSWITCH_INTERNAL=1` and open **Developer tools**. It contains
all 14 contract fixtures and the separately labeled riding simulation.

If Expo reports that the build succeeded and installed the app before failing to activate the simulator window, open **Device Hub** on Xcode 27 and launch **StayOrSwitch** from the simulator Home Screen. With only one simulator booted, `xcrun simctl launch booted com.stayorswitch.app` also starts the installed app directly.

## Install on a personal iPhone

1. Unlock and cable-connect the iPhone to the Mac. Accept **Trust This Computer** if prompted. In **Xcode → Settings → Apple Accounts**, sign in and select your **Personal Team** or an existing developer team.
2. Open `ios/StayOrSwitch.xcworkspace` after the simulator build generates it and installs Pods. Select the app target and **Signing & Capabilities**, enable **Automatically manage signing**, and select your team. If the default bundle ID is unavailable to your team, set a unique one using `STAYORSWITCH_IOS_BUNDLE_ID` when generating the project. The demo configuration omits the remote notification entitlement so Personal Team provisioning can succeed.
3. Choose the physical iPhone in Xcode’s destination selector. If prompted, enable **Settings → Privacy & Security → Developer Mode** on the phone, restart it, and confirm after restart. In Xcode, choose **Product → Scheme → Edit Scheme → Run → Info**, set **Build Configuration** to **Release**, and press **Run**. Ensure the API URL is unset before starting Xcode for this demo build.
4. With Google Maps installed and connectivity enabled, search for Times Square
   in StayOrSwitch and tap **Continue in Google Maps**. Allow notifications and
   leave Google Maps open for about 10 seconds. Touch and hold the banner to
   expand it. **Stay on N** saves the choice and dismisses the alert. Check that
   the same Maps screen is still visible. Start a second demo, expand the alert,
   and choose **Switch to 7**. Verify the new transit directions show Queensboro
   Plaza and Times Sq–42 St. Google Maps chooses which transit options it
   shows. Look for the 7 toward Manhattan and 34 St–Hudson Yards.
5. Repeat with a normal tap to see the in-app recommendation. Test a locked
   phone and a cold launch separately. For the offline check, unplug the phone,
   stop Metro, turn on Airplane Mode, and turn off Wi-Fi. The demo can search,
   schedule, expand, and record a decision offline. Fresh Maps directions may
   need internet.
6. To verify cancellation, tap **Stop demo** before the 10 seconds elapse.
   Leave another banner unanswered for two minutes, then try the notification
   actions. It should not open fresh Maps directions. Reopen the app after
   choosing Stay or Switch to check that another response cannot act on the
   same notification.

The generated `RecommendationContent` extension target uses its own bundle
identifier. Set its signing team to the same Personal Team as the app target.
If extension provisioning fails, regenerate with
`STAYORSWITCH_STANDARD_NOTIFICATIONS=1 npx expo prebuild --platform ios --clean`
and rebuild. The standard expanded iOS notification still offers both actions.
The rich card and standard actions use local notifications and host-owned
persistence. No App Group or push entitlement is needed for the demo.

Personal Team provisioning typically needs rebuilding and reinstalling after
seven days.

When changing the bundle ID or APNs environment, regenerate the ignored iOS project with `npx expo prebuild --platform ios --clean`. This replaces the generated project and its local Xcode signing settings. Use the same environment when building.

## Live device testing

Set `EXPO_PUBLIC_STAYORSWITCH_API_URL` to an approved HTTPS service URL before building to expose **Live pilot**. Enter a provisioned pilot credential in the application. The credential stays in Keychain. For APNs, regenerate and build with `STAYORSWITCH_APNS_ENVIRONMENT=development` for sandbox testing or `production` for a matching distribution profile. Use an Apple Developer Program team and a push-enabled identifier matching the server's APNs topic. Test denied permissions and Focus, foreground and background delivery, cold launch, expired action, duplicate response, offline stop, and Maps installed and uninstalled.

## Verify the native demo logic

From `mobile`, run the Swift checks on a Mac with Xcode selected.

```sh
swiftc modules/demo-decisions/ios/DemoTripStore.swift \
  modules/demo-decisions/tests/main.swift -o /tmp/stayorswitch-native-tests
/tmp/stayorswitch-native-tests

swiftc modules/trip-location/ios/TripLocationStore.swift \
  modules/trip-location/tests/main.swift -o /tmp/stayorswitch-location-tests
/tmp/stayorswitch-location-tests
```

Google Maps can show an options list first. Capture that screen and the screen
after selecting a transit option separately. A visible **Start** button and
active guidance after pressing it are separate observations. Test the same
Queensboro Plaza origin before arrival and near the station to check how
proximity affects the result.

On the development iPhone, the native fixed-origin link opened transit
options from Astoria Blvd. The native link with a blank origin instead
showed routes from the device location. An HTTPS transit link with
`dir_action=navigate` still showed options from Queensboro Plaza. Using
the station coordinates showed **Dropped pin** as the origin. The demo
uses the station-name links. A previous physical run exposed **Start**
on a Queensboro Plaza route detail with the W displayed first.

An Expo JavaScript export validates bundling. A native build and real-device verification are separate checks. See the service guide for flags, authorization and limits.

## Destination-first pilot and branding

Set `EXPO_PUBLIC_STAYORSWITCH_API_URL` to a trusted HTTPS origin before building
Release. Enter the per-install pilot access code on the home screen. Search,
choose a place, review the route, and tap **Continue in Google Maps**. Choose
**Change origin** for an NYC preview when the phone is elsewhere. A manual-origin
preview never asserts the phone is at that origin. **Try the Times Square demo**
works without an access code, providers, or backend. A build without an API URL
opens directly to the demo.

Edit `assets/branding/logo.svg` and regenerate PNGs with
`python3 scripts/export-branding.py` (requires Pillow). Expo prebuild generates
the native icon and splash from the checked-in assets. Test the icon, cold
startup, and the notification content extension together in a signed Release.

## Milestone 2 phone checks

1. For a manual preview, search for **Times Square**. Tap **Change origin**
   and select **Hayden LIC Apartments**. Confirm the **Preview from**
   label and review the route before opening Maps.
2. Tap **Save commute** on the intended route. Return to a fresh home screen
   and tap **Open saved commute**. Resolve the origin and confirm that fresh
   candidates appear. The saved service pattern is used when it matches a
   fresh option.
3. Open **Try the Times Square demo**. While Maps is visible, hold the
   notification to expand it. Verify the N and 7 badges and both actions.
   On separate runs, check that Stay leaves the Maps screen alone and Switch
   keeps Times Square as the destination.
4. Reopen in Airplane Mode with Wi-Fi off. Use **Run demo here** if Maps
   cannot open, and verify the local alert and decision. Restore connectivity
   before attempting fresh Google Maps directions.

Record different outcomes for app registration, Maps handoff, and actual
transit guidance. See the [team handoff](../STAYORSWITCH_TEAM_HANDOFF.md) for
live evidence and the remaining device checks.


### Monitoring in the live pilot

**Continue in Google Maps** starts a current-location shadow trip. Reopening
StayOrSwitch restores its status. **Stop monitoring** ends the server session.
A quiet or unavailable rider observation can pause ETA scoring while the trip
remains registered. This build uses the initial origin observation and does not
infer boarding from a Maps launch. Manual-origin previews stay hypothetical.
The offline Times Square demo is available independently of the live pilot.

When reusing a generated iOS workspace, verify that `ios/Podfile.lock`
includes `ExpoCrypto`, `ExpoLocation`, `ExpoSplashScreen`, `DemoDecisions`, and
`TripLocation`. If the workspace predates live search, branding, or Milestone 4A
location buffering, regenerate it with `npx expo prebuild --platform ios --clean`
and rebuild before installing the Release. A successful Xcode compile alone does
not detect missing JavaScript-facing Expo modules.

### Milestone 4A trip-scoped location & buffering

- **Authorization & lifecycle:** Uses `WhenInUse` permission paired with
  `UIBackgroundModes: ["location"]` and iOS 17+ `CLBackgroundActivitySession`
  started while StayOrSwitch is foregrounded before opening Google Maps.
  No `Always` authorization is requested. User force-quit terminates
  `CLBackgroundActivitySession` per iOS rules; cold relaunch reconciles buffered
  observations and pending stops against `GET /v2/trips/{trip_id}`.
- **Protected storage & credentials:** Pending observations persist in
  `Application Support/StayOrSwitch/trip-observations.json` with
  `.completeFileProtectionUntilFirstUserAuthentication` (capped at 400 events
  with explicit `buffer_overflow` gap marking). The active upload bearer token
  is stored in Keychain (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`) and
  scoped to the trip. A pending offline stop retains its credential through
  acknowledgement. It is cleared on confirmed stop, expiry, or `401`.
  Temporary upload files are deleted after
  background `URLSession` completion or cancellation.
- **Local-first stop & consent:** **Stop monitoring** halts Core Location and
  purges buffered coordinates immediately even when offline, persisting a
  pending server-stop request for idempotent `DELETE` reconciliation. Declining
  trip-scoped consent opens Google Maps without background location or server
  monitoring. The offline Times Square demo never requests location permissions.
- **Tailscale cellular check:** With `EXPO_PUBLIC_STAYORSWITCH_API_URL=https://rahuls-macbook-pro.tailaea7ff.ts.net`,
  Safari on the physical iPhone (Wi-Fi off, cellular data on) verified
  `GET /health` returning `{"status":"ok"}`. Authenticated app connectivity,
  succeeded on the installed audit Release. Confirm Wi-Fi was off for an
  app-level cellular pass. Trip restoration, **Stop monitoring**, and location
  behavior still need the device checks below.


### Physical 4A closeout

The existing Tailscale approval and the owner's successful cellular Safari
health check are sufficient to begin app testing. Use the signed pilot build.

1. Disable Wi-Fi, leave cellular and Tailscale connected, and open the app.
   Verify the saved pilot credential displays **Pilot connected**. To exercise
   authentication without a Google call, enter your existing pilot credential
   if prompted and confirm that access succeeds.
2. In NYC, select a current-location subway route. Confirm it and grant
   **Allow monitoring for this trip**. Open Maps and look for the iOS location
   indicator. Walk above ground, lock and unlock, and check that the app still
   reports the same trip on return. Record app status and observed timestamps.
3. With that trip running, interrupt connectivity, take a short walk and
   reconnect. Check buffering and eventual upload. Repeat offline and tap
   **Stop monitoring** before reconnecting. Location collection should end
   locally. After going online, verify the pending stop clears and the server
   reports **Stopped**. Reopening the app should not revive a stopped trip.
4. On separate trips, force-quit and reopen, revoke location permission in
   Settings, and leave a trip beyond expiry while the phone is locked. Record
   observed collection, restoration, error and upload behavior. Background
   execution and relaunch timing are controlled by iOS.
5. In Airplane Mode try the Times Square demo and expand its native card.
   Run Stay and Switch separately. Validate actual Maps handoff with
   connectivity when needed.

Outside NYC, use the demo and transport checks or a separate fixture backend
and test build for location mechanics. Classify a walk with a fixture route as
a device test. Manual previews never stand in for observed subway travel.

### Milestone 4B device and research checks

4B uses the existing signed 4A app and trip consent workflow. Follow the
physical 4A checklist before taking the device onto the research corridor.
Use the [4B field protocol](../stayorswitch_handoff/milestone-4b-research.md) for
independent boarding, transfer walking and final egress observations.

### Controlled notification tests

With internal tools enabled and a configured rehearsal backend, the app offers
**Controlled notification test**. Use the [Milestone 3C runbook](../stayorswitch_handoff/milestone-3c-runbook.md)
for fake delivery, simulator injection, and future signed-device APNs acceptance.
