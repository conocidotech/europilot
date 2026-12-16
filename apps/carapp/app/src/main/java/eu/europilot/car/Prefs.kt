package eu.europilot.car

import android.content.Context

/** What the app remembers: the account session, the chosen comma, and where it was last seen
 *  on the LAN. The manual host is an optional override; normally the app needs no IP. */
object Prefs {
  private const val FILE = "europilot"
  private const val KEY_HOST = "comma_host"
  private const val KEY_COOKIE = "session_cookie"
  private const val KEY_DONGLE = "dongle_id"
  private const val KEY_NAME = "device_name"
  private const val KEY_LAN = "comma_lan"

  private fun p(ctx: Context) = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE)

  fun host(ctx: Context): String? = p(ctx).getString(KEY_HOST, null)?.ifBlank { null }
  fun setHost(ctx: Context, host: String) = p(ctx).edit().putString(KEY_HOST, host.trim()).apply()

  fun cookie(ctx: Context): String? = p(ctx).getString(KEY_COOKIE, null)
  fun dongle(ctx: Context): String? = p(ctx).getString(KEY_DONGLE, null)
  fun deviceName(ctx: Context): String? = p(ctx).getString(KEY_NAME, null)

  fun setAccount(ctx: Context, cookie: String, dongle: String, name: String) =
    p(ctx).edit().putString(KEY_COOKIE, cookie).putString(KEY_DONGLE, dongle).putString(KEY_NAME, name).apply()

  fun logout(ctx: Context) = p(ctx).edit().remove(KEY_COOKIE).remove(KEY_DONGLE).remove(KEY_NAME).remove(KEY_LAN).apply()

  /** Last LAN addresses the comma reported via the server: lets the local stream work on the
   *  comma's hotspot even when the phone has no internet there. */
  fun lan(ctx: Context): List<String> =
    p(ctx).getString(KEY_LAN, null)?.split(",")?.filter { it.isNotBlank() } ?: emptyList()
  fun setLan(ctx: Context, lan: List<String>) = p(ctx).edit().putString(KEY_LAN, lan.joinToString(",")).apply()
}
