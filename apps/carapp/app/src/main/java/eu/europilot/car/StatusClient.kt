package eu.europilot.car

import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.CopyOnWriteArraySet

/**
 * Reads GET /stream (Server-Sent Events) from the comma and keeps the latest HudState.
 * Read-only: it only ever issues GET. A watchdog flips to DISCONNECTED once no event
 * arrived for HudState.STALE_MS, so a dead link never leaves an old limit on screen.
 */
object StatusClient {
  const val PORT = 8765

  private val main = Handler(Looper.getMainLooper())
  private val listeners = CopyOnWriteArraySet<(HudState) -> Unit>()
  @Volatile private var host: String? = null
  @Volatile private var lastEventMs = 0L
  @Volatile private var worker: Thread? = null
  @Volatile var state: HudState = HudState.DISCONNECTED
    private set

  fun addListener(l: (HudState) -> Unit) { listeners.add(l); l(state) }
  fun removeListener(l: (HudState) -> Unit) { listeners.remove(l) }

  @Synchronized fun start(newHost: String) {
    if (newHost == host && worker?.isAlive == true) return
    host = newHost
    worker?.interrupt()
    worker = Thread({ loop(newHost) }, "europilot-sse").apply { isDaemon = true; start() }
    main.removeCallbacks(watchdog)
    main.postDelayed(watchdog, 500)
  }

  @Synchronized fun stop() {
    host = null
    worker?.interrupt()
    worker = null
    main.removeCallbacks(watchdog)
    publish(HudState.DISCONNECTED)
  }

  private val watchdog = object : Runnable {
    override fun run() {
      if (state.connected && HudState.isStale(lastEventMs, SystemClock.elapsedRealtime())) {
        publish(HudState.DISCONNECTED)
      }
      if (host != null) main.postDelayed(this, 500)
    }
  }

  private fun loop(h: String) {
    while (host == h && !Thread.currentThread().isInterrupted) {
      var conn: HttpURLConnection? = null
      try {
        conn = (URL("http://$h:$PORT/stream").openConnection() as HttpURLConnection).apply {
          requestMethod = "GET"
          connectTimeout = 3000
          readTimeout = HudState.STALE_MS.toInt() * 2
        }
        BufferedReader(InputStreamReader(conn.inputStream, Charsets.UTF_8)).use { r ->
          while (host == h) {
            val line = r.readLine() ?: break
            if (!line.startsWith("data: ")) continue
            val s = HudState.parse(line.substring(6))
            if (s.connected) lastEventMs = SystemClock.elapsedRealtime()
            if (s != state) publish(s)
          }
        }
      } catch (e: Exception) {
        // fall through to retry; the watchdog shows "geen verbinding"
      } finally {
        conn?.disconnect()
      }
      try { Thread.sleep(1000) } catch (e: InterruptedException) { return }
    }
  }

  private fun publish(s: HudState) {
    state = s
    main.post { listeners.forEach { it(s) } }
  }
}
