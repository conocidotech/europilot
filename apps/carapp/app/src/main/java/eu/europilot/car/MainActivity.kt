package eu.europilot.car

import android.os.Bundle
import android.text.InputType
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

/** Phone side: log in with the app.europilot.eu account, pick the comma, see the same status.
 *  The comma's IP is not needed: the app finds the local stream itself (optional override below). */
class MainActivity : AppCompatActivity() {
  private lateinit var status: TextView
  private lateinit var account: TextView
  private val onState: (HudState) -> Unit = { s ->
    val via = when (StatusClient.route) { Route.LOCAL -> "lokaal"; Route.SERVER -> "via app.europilot.eu"; Route.NONE -> null }
    status.text = (listOfNotNull(s.limitLine(), s.aheadLine(), s.statusLine()) + listOfNotNull(via?.let { "($it)" }))
      .joinToString("\n")
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    val pad = (16 * resources.displayMetrics.density).toInt()
    account = TextView(this)
    val user = EditText(this).apply { hint = "Gebruikersnaam (app.europilot.eu)"; inputType = InputType.TYPE_CLASS_TEXT }
    val pass = EditText(this).apply {
      hint = "Wachtwoord"
      inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
    }
    val login = Button(this).apply { text = "Inloggen" }
    val devices = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
    login.setOnClickListener {
      val u = user.text.toString().trim()
      val p = pass.text.toString()
      if (u.isEmpty() || p.isEmpty()) return@setOnClickListener
      account.text = "Bezig met inloggen…"
      Thread {
        val cookie = ServerApi.login(u, p)
        val list = cookie?.let { ServerApi.myDevices(it) }
        runOnUiThread {
          devices.removeAllViews()
          when {
            cookie == null -> account.text = "Inloggen mislukt: controleer gebruikersnaam en wachtwoord."
            list == null -> account.text = "Ingelogd, maar de lijst met comma's kon niet worden opgehaald."
            list.isEmpty() -> account.text = "Er staat nog geen comma op dit account."
            else -> {
              account.text = "Kies je comma:"
              for (d in list) devices.addView(Button(this).apply {
                text = d.name + if (d.online) " · online" else " · offline"
                setOnClickListener {
                  Prefs.setAccount(this@MainActivity, cookie, d.dongleId, d.name)
                  pass.setText("")
                  devices.removeAllViews()
                  showAccount()
                  StatusClient.start(this@MainActivity)
                }
              })
            }
          }
        }
      }.start()
    }
    val logout = Button(this).apply {
      text = "Uitloggen"
      setOnClickListener { Prefs.logout(this@MainActivity); showAccount(); StatusClient.start(this@MainActivity) }
    }
    val host = EditText(this).apply {
      hint = "Optioneel: IP-adres van de comma"
      inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
      setText(Prefs.host(this@MainActivity) ?: "")
    }
    val save = Button(this).apply {
      text = "IP-adres opslaan"
      setOnClickListener { Prefs.setHost(this@MainActivity, host.text.toString()); StatusClient.start(this@MainActivity) }
    }
    status = TextView(this).apply { textSize = 20f; setPadding(0, pad, 0, 0) }
    val note = TextView(this).apply {
      text = "Zet op de comma de toggle EuropilotHudStream aan voor de snelle lokale verbinding. " +
        "Alleen weergave: deze app kan de auto niet bedienen."
      setPadding(0, pad, 0, 0)
    }
    setContentView(LinearLayout(this).apply {
      orientation = LinearLayout.VERTICAL
      setPadding(pad, pad, pad, pad)
      addView(account); addView(user); addView(pass); addView(login); addView(devices); addView(logout)
      addView(status); addView(host); addView(save); addView(note)
    })
    showAccount()
    StatusClient.start(this)
  }

  private fun showAccount() {
    account.text = Prefs.deviceName(this)?.let { "Verbonden met: $it" } ?: "Log in om je comma te kiezen."
  }

  override fun onStart() { super.onStart(); StatusClient.addListener(onState) }
  override fun onStop() { StatusClient.removeListener(onState); super.onStop() }
}
