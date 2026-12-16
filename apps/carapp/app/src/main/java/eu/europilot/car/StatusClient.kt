package eu.europilot.car

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.CopyOnWriteArraySet

/**
 * Keeps the latest HudState from two routes and shows the best one (RoutePicker):
 *  - LOCAL: GET /stream (SSE) from the comma on the same network. Its address comes from the
 *    comma itself via the server (Prefs.lan), or from the optional manual host.
 *  - SERVER: GET /api/devices/{id}/hud on app.europilot.eu with the account session, ~2x a second.
 * Read-only: only GETs (plus the login in ServerApi). A watchdog shows DISCONNECTED as soon as
 * neither route is fresh, so a dead link never leaves an old limit on screen.
 */
object StatusClient {
  const val PORT = 8765
  private const val SERVER_POLL_MS = 500L

  private val main = Handler(Looper.getMainLooper())
  private val listeners = CopyOnWriteArraySet<(HudState) -> Unit>()
  @Volatile private var app: Context? = null
  @Volatile private var generation = 0
  @Volatile private var localLastMs = 0L
  @Volatile private var serverLastMs = 0L
  @Volatile private var localState: HudState = HudState.DISCONNECTED
  @Volatile private var serverState: HudState = HudState.DISCONNECTED
  @Volatile var state: HudState = HudState.DISCONNECTED
    private set
  @Volatile var route: Route = Route.NONE
    private set

  fun addListener(l: (HudState) -> Unit) { listeners.add(l); l(state) }
  fun removeListener(l: (HudState) -> Unit) { listeners.remove(l) }

  /** (Re)start both routes from what Prefs holds now. Safe to call repeatedly. */
  @Synchronized fun start(ctx: Context) {
    app = ctx.applicationContext
    val gen = ++generation
    Thread({ localLoop(gen) }, "europilot-local").apply { isDaemon = true; start() }
    Thread({ serverLoop(gen) }, "europilot-server").apply { isDaemon = true; start() }
    main.removeCallbacks(watchdog)
    main.postDelayed(watchdog, 500)
  }

  @Synchronized fun stop() {
    generation++
    main.removeCallbacks(watchdog)
    localLastMs = 0; serverLastMs = 0
    choose()
  }

  private val watchdog = object : Runnable {
    override fun run() {
      choose()
      if (app != null) main.postDelayed(this, 500)
    }
  }

  private fun localCandidates(ctx: Context): List<String> =
    (listOfNotNull(Prefs.host(ctx)) + Prefs.lan(ctx)).distinct()

  private fun localLoop(gen: Int) {
    var i = 0
    while (gen == generation) {
      val ctx = app ?: return
      val hosts = localCandidates(ctx)
      if (hosts.isEmpty()) { if (!pause(2000)) return; continue }
      val h = hosts[i++ % hosts.size]
      var conn: HttpURLConnection? = null
      try {
        conn = (URL("http://$h:$PORT/stream").openConnection() as HttpURLConnection).apply {
          requestMethod = "GET"
          connectTimeout = 1500
          readTimeout = HudState.STALE_MS.toInt() * 2
        }
        BufferedReader(InputStreamReader(conn.inputStream, Charsets.UTF_8)).use { r ->
          while (gen == generation) {
            val line = r.readLine() ?: break
            if (!line.startsWith("data: ")) continue
            val s = HudState.parse(line.substring(6))
            if (s.connected) localLastMs = SystemClock.elapsedRealtime()
            localState = s
            choose()
          }
        }
      } catch (e: Exception) {
        // next candidate; the watchdog falls back to the server route
      } finally {
        conn?.disconnect()
      }
      if (!pause(1000)) return
    }
  }

  private fun serverLoop(gen: Int) {
    while (gen == generation) {
      val ctx = app ?: return
      val cookie = Prefs.cookie(ctx)
      val dongle = Prefs.dongle(ctx)
      if (cookie != null && dongle != null) {
        val json = ServerApi.hud(cookie, dongle)
        if (json != null) {
          val s = HudState.parse(json)
          if (s.connected) serverLastMs = SystemClock.elapsedRealtime()
          serverState = s
          val lan = ServerApi.parseLan(json)
          if (lan.isNotEmpty() && lan != Prefs.lan(ctx)) Prefs.setLan(ctx, lan)
          choose()
        }
      }
      if (!pause(SERVER_POLL_MS)) return
    }
  }

  private fun pause(ms: Long): Boolean = try { Thread.sleep(ms); true } catch (e: InterruptedException) { false }

  @Synchronized private fun choose() {
    val r = RoutePicker.pick(localLastMs, serverLastMs, SystemClock.elapsedRealtime())
    val s = when (r) {
      Route.LOCAL -> localState
      Route.SERVER -> serverState
      Route.NONE -> HudState.DISCONNECTED
    }
    if (s != state || r != route) {
      state = s
      route = r
      main.post { listeners.forEach { it(s) } }
    }
  }
}
