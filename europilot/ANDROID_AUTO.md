# Europilot on the car screen via Android Auto (EUROPILOT-79)

Goal: show europilot's driving info on the head unit — speed limit (with
source), the next camera / roundabout / bump with distance, engaged state and
the active alert. Display only: nothing on this path can steer, accelerate,
brake or change a driving Param.

## Which Android Auto category (decided 2026-12-12, before any UI)

Third-party apps on Android Auto must use the Car App Library and belong to one
supported category (developer.android.com/training/cars). Measured against the
live docs and the car app quality guidelines:

| Category | Fits? | Why |
|---|---|---|
| Navigation | **only real fit** | The only category that may draw a map surface and put "speed limit, road obstructions, etc." on it (quality rule NF-2); alerts (e.g. a speed trap) exist only in `NavigationTemplate`. But NF-1: *"The app must provide turn-by-turn navigation directions."* |
| POI | no | Parking / charging / fuel; must offer "meaningful functionality relevant to driving" around places, not live driving state |
| Weather | no | Weather content only (WE-1) |
| IoT | no | Controlling devices at home; also no map surface |
| anything else | no | PC-1: *"The app must not include features outside the app types intended for cars."* |

**Consequence:** a pure "europilot HUD" app has no category and would not pass
Play review. To ship via Play it has to be a navigation app with real
turn-by-turn routing, which is exactly EUROPILOT-49 (self-hosted Valhalla/OSRM,
no Mapbox/comma token). Speed limit, cameras, roundabouts and bumps then ride on
the navigation map, where NF-2 explicitly allows them.

## Plan

1. **Phase 1 — own use, no Play.** A navigation-category Car App Library app,
   installed outside Play and enabled through Android Auto's developer setting
   "Unknown sources". Map surface with our data; turn-by-turn not yet present.
   Tested on Google's Desktop Head Unit (DHU) and in the car. This proves the
   device → phone → screen chain (latency < 500 ms, "geen verbinding" on loss)
   without waiting for routing.
2. **Phase 2 — Play.** Add turn-by-turn from EUROPILOT-49, satisfy the NF rules
   (NF-3 notifications, NF-4 cluster, NF-5 yield to another nav app, NF-6
   navigation intents, NF-7 simulated test drive), then submit.

## Rules we take from the quality guidelines now

* No animation (SA-1), no auto-scrolling text (ST-1); map text >= 24dp, icons
  >= 36x36dp; light and dark theme (TH-1).
* Alerts only inside `NavigationTemplate`, ~10 s.
* The navigation audio channel is only for navigation instructions (DD-1): no
  camera beeps over it.
* Refreshing the same template type counts as a refresh, not a new step, so
  updating distance/speed limit does not hit the template quota.

## Data path (decided 2026-12-12: server by default, local when possible)

Two routes, the app picks per moment (`RoutePicker`):

* **Server (default).** The comma's signed telemetry (~1 Hz) carries a `hud` block;
  app.europilot.eu stores it only from a device with a pinned key (EUROPILOT-81/42) and
  serves it to the logged-in owner at `GET /api/devices/{id}/hud`. Older than 3 s =
  `connected: false`. The app logs in with the account, picks the comma from
  `GET /api/me/devices`; no IP setting.
* **Local (automatic).** The `hud` block also carries the comma's private LAN addresses.
  The app remembers them and tries `http://<addr>:8765/stream` (opt-in Param
  `EuropilotHudStream`); while that stream is fresh it wins, so on the comma's hotspot the
  screen keeps working without internet. A manual IP stays as an optional override.

Neither route fresh = "geen verbinding", never a stale limit.

## Open

* Whether Google accepts a navigation app whose main value is the driving-assist
  overlay is a Play review decision; the docs do not answer it. Phase 1 does not
  depend on it.
* StarPilot's StarPort is the inspiration only; no code is taken (licence of
  that fork includes sunnypilot code under a permission-required licence).

## Signing (decided 2026-12-12)

The car app is always signed with one fixed key, also in CI, so a new version installs
as an update instead of being refused. Keystore and password live in Keeper
(`europilot-carapp-keystore-b64`, `europilot-carapp-keystore-password`) and as the repo
secrets `CARAPP_KEYSTORE_B64` / `CARAPP_KEYSTORE_PASSWORD`. The `carapp` workflow fails
without them and fails if the APK's certificate is not
`8D:C2:B2:C0:06:16:62:E1:EB:DF:7C:A2:4C:35:F9:0B:AC:02:D2:D5:CC:68:02:2E:B8:66:87:EE:0B:39:7F:9E`.
Losing this key means uninstalling the app on every phone.
