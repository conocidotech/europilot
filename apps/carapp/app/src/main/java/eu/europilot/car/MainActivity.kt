package eu.europilot.car

import android.os.Bundle
import android.text.InputType
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

/** Phone side: enter the comma's address on the hotspot, and see the same status. */
class MainActivity : AppCompatActivity() {
  private lateinit var status: TextView
  private val onState: (HudState) -> Unit = { s ->
    status.text = listOfNotNull(s.limitLine(), s.aheadLine(), s.statusLine()).joinToString("\n")
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    val pad = (16 * resources.displayMetrics.density).toInt()
    val host = EditText(this).apply {
      hint = "IP-adres van de comma, bv. 192.168.43.120"
      inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
      setText(Prefs.host(this@MainActivity) ?: "")
    }
    val save = Button(this).apply {
      text = "Opslaan en verbinden"
      setOnClickListener {
        val h = host.text.toString().trim()
        if (h.isNotEmpty()) { Prefs.setHost(this@MainActivity, h); StatusClient.start(h) }
      }
    }
    status = TextView(this).apply { textSize = 20f; setPadding(0, pad, 0, 0) }
    val note = TextView(this).apply {
      text = "Zet op de comma de toggle EuropilotHudStream aan. Alleen weergave: deze app kan de auto niet bedienen."
      setPadding(0, pad, 0, 0)
    }
    setContentView(LinearLayout(this).apply {
      orientation = LinearLayout.VERTICAL
      setPadding(pad, pad, pad, pad)
      addView(host); addView(save); addView(status); addView(note)
    })
    Prefs.host(this)?.let { StatusClient.start(it) }
  }

  override fun onStart() { super.onStart(); StatusClient.addListener(onState) }
  override fun onStop() { StatusClient.removeListener(onState); super.onStop() }
}
