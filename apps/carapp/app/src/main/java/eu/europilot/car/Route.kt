package eu.europilot.car

/** Where the car screen's data comes from. Pure: the choice is tested on the JVM. */
enum class Route { LOCAL, SERVER, NONE }

object RoutePicker {
  /** The server answers "connected:false" past 3 s itself; this bounds a dead link to the server. */
  const val SERVER_STALE_MS = 3000L

  /** Local wins whenever it is fresh (same network, lowest latency); else the server; else nothing,
   *  so the screen says "geen verbinding" -- never an old limit from either route. */
  fun pick(localLastMs: Long, serverLastMs: Long, nowMs: Long): Route = when {
    !HudState.isStale(localLastMs, nowMs) -> Route.LOCAL
    serverLastMs > 0 && nowMs - serverLastMs <= SERVER_STALE_MS -> Route.SERVER
    else -> Route.NONE
  }
}
