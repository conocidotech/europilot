package eu.europilot.car

import org.json.JSONObject

/** What the car screen shows. Pure: parsing and wording are tested on the JVM. */
data class HudState(
  val connected: Boolean,
  val limitKmh: Int? = null,
  val limitSource: String? = null,
  val aheadKind: String? = null,
  val aheadDistanceM: Int? = null,
  val engaged: Boolean? = null,
  val alert: String? = null,
) {
  companion object {
    /** No event for this long and the screen says "geen verbinding" -- never an old limit. */
    const val STALE_MS = 1500L

    val DISCONNECTED = HudState(connected = false)

    /** Parse one snapshot from europilot/hud_stream.py (schema 1). Anything the comma
     *  marked not-ok stays null. A malformed or unknown-schema payload is disconnected. */
    fun parse(json: String): HudState = try {
      val o = JSONObject(json)
      if (o.optInt("schema", -1) != 1 || o.has("error") || o.has("starting")) {
        DISCONNECTED
      } else {
        val sl = o.optJSONObject("speed_limit")
        val ah = o.optJSONObject("ahead")
        val op = o.optJSONObject("openpilot")
        val next = if (ah?.optBoolean("ok") == true) ah.optJSONObject("next") else null
        val slOk = sl?.optBoolean("ok") == true
        val opOk = op?.optBoolean("ok") == true
        HudState(
          connected = true,
          limitKmh = if (slOk) sl!!.optInt("kmh").takeIf { it > 0 } else null,
          limitSource = if (slOk) sl!!.optString("source").ifBlank { null } else null,
          aheadKind = next?.optString("kind")?.ifBlank { null },
          aheadDistanceM = next?.optInt("distance_m", -1)?.takeIf { it >= 0 },
          engaged = if (opOk) op!!.optBoolean("engaged") else null,
          alert = if (opOk && !op!!.isNull("alert")) op.optString("alert").ifBlank { null } else null,
        )
      }
    } catch (e: Exception) {
      DISCONNECTED
    }

    fun isStale(lastEventMs: Long, nowMs: Long): Boolean =
      lastEventMs <= 0 || nowMs - lastEventMs > STALE_MS
  }

  /** Dutch, short: one line per fact, for the template text and the phone screen. */
  fun limitLine(): String = when {
    !connected -> "Geen verbinding met de comma"
    limitKmh == null -> "Maximumsnelheid onbekend"
    limitSource != null -> "$limitKmh km/u · $limitSource"
    else -> "$limitKmh km/u"
  }

  fun aheadLine(): String? {
    if (!connected || aheadKind == null || aheadDistanceM == null) return null
    val what = when (aheadKind) {
      "camera" -> "Flitser"
      "roundabout" -> "Rotonde"
      "bump" -> "Drempel"
      else -> return null
    }
    return "$what over ${distanceText(aheadDistanceM)}"
  }

  fun statusLine(): String? = when {
    !connected || engaged == null -> null
    alert != null -> alert
    engaged -> "openpilot actief"
    else -> "openpilot uit"
  }
}

/** Round like a navigation app: 10 m steps below 1 km, then 0.1 km. */
fun distanceText(m: Int): String = when {
  m < 1000 -> "${(m / 10) * 10} m"
  else -> String.format(java.util.Locale.forLanguageTag("nl-NL"), "%.1f km", m / 1000.0)
}
