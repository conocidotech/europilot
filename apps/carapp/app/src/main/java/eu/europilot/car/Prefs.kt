package eu.europilot.car

import android.content.Context

object Prefs {
  private const val FILE = "europilot"
  private const val KEY_HOST = "comma_host"

  fun host(ctx: Context): String? =
    ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getString(KEY_HOST, null)?.ifBlank { null }

  fun setHost(ctx: Context, host: String) =
    ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putString(KEY_HOST, host.trim()).apply()
}
