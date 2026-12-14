package eu.europilot.car

import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import org.json.JSONObject

/** app.europilot.eu, read-only apart from logging in. Network calls block: call off the main thread. */
object ServerApi {
  const val BASE = "https://app.europilot.eu"

  data class Device(val dongleId: String, val name: String, val online: Boolean)

  /** Log in like the web page does; the session cookie, or null on wrong credentials. */
  fun login(user: String, password: String): String? {
    val body = "username=" + URLEncoder.encode(user, "UTF-8") + "&password=" + URLEncoder.encode(password, "UTF-8")
    val c = (URL("$BASE/login").openConnection() as HttpURLConnection).apply {
      requestMethod = "POST"
      instanceFollowRedirects = false
      doOutput = true
      connectTimeout = 5000
      readTimeout = 5000
      setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
    }
    return try {
      c.outputStream.use { it.write(body.toByteArray()) }
      if (c.responseCode != 303) null else sessionCookie(c.headerFields["Set-Cookie"] ?: emptyList())
    } finally {
      c.disconnect()
    }
  }

  fun myDevices(cookie: String): List<Device>? = get("/api/me/devices", cookie)?.let { parseDevices(it) }

  /** The raw HUD JSON for one comma, or null when the call failed (401 = logged out included). */
  fun hud(cookie: String, dongle: String, timeoutMs: Int = 2000): String? =
    get("/api/devices/" + URLEncoder.encode(dongle, "UTF-8") + "/hud", cookie, timeoutMs)

  private fun get(path: String, cookie: String, timeoutMs: Int = 5000): String? {
    val c = (URL(BASE + path).openConnection() as HttpURLConnection).apply {
      requestMethod = "GET"
      connectTimeout = timeoutMs
      readTimeout = timeoutMs
      setRequestProperty("Cookie", cookie)
    }
    return try {
      if (c.responseCode != 200) null else c.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
    } catch (e: Exception) {
      null
    } finally {
      c.disconnect()
    }
  }

  // --- pure, tested on the JVM ---

  fun sessionCookie(setCookie: List<String>): String? =
    setCookie.map { it.substringBefore(';').trim() }.firstOrNull { it.startsWith("session=") && it.length > 8 }

  fun parseDevices(json: String): List<Device> = try {
    val arr = JSONObject(json).getJSONArray("devices")
    (0 until arr.length()).map { i ->
      val o = arr.getJSONObject(i)
      Device(o.getString("dongle_id"), o.optString("name").ifBlank { o.getString("dongle_id") }, o.optBoolean("online"))
    }
  } catch (e: Exception) {
    emptyList()
  }

  /** LAN addresses the comma reported inside its HUD; only private IPv4 is believed. */
  fun parseLan(json: String): List<String> = try {
    val arr = JSONObject(json).optJSONArray("lan")
    if (arr == null) emptyList() else (0 until arr.length()).map { arr.optString(it) }.filter { isPrivateIpv4(it) }.take(4)
  } catch (e: Exception) {
    emptyList()
  }

  fun isPrivateIpv4(s: String): Boolean {
    val p = s.split(".").map { it.toIntOrNull() ?: return false }
    if (p.size != 4 || p.any { it !in 0..255 }) return false
    return p[0] == 10 || (p[0] == 172 && p[1] in 16..31) || (p[0] == 192 && p[1] == 168)
  }
}
