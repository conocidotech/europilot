package eu.europilot.car

import androidx.car.app.AppManager
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.ActionStrip
import androidx.car.app.model.Template
import androidx.car.app.navigation.model.MessageInfo
import androidx.car.app.navigation.model.NavigationTemplate
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner

/**
 * One screen: a NavigationTemplate whose map surface carries the speed-limit roundel
 * (HudRenderer) and whose message card carries the text. Display only -- the only
 * action is the app's own label; nothing here can reach the car.
 */
class HudScreen(carContext: CarContext) : Screen(carContext), DefaultLifecycleObserver {
  private val renderer = HudRenderer(carContext)
  private var shown: HudState? = null

  private val onState: (HudState) -> Unit = { s ->
    renderer.render(s)
    // Same template type = a refresh, not a new step; only refresh when the text changes.
    if (shown == null || shown!!.limitLine() != s.limitLine() || shown!!.aheadLine() != s.aheadLine()
        || shown!!.statusLine() != s.statusLine()) {
      shown = s
      invalidate()
    }
  }

  init {
    lifecycle.addObserver(this)
  }

  override fun onCreate(owner: LifecycleOwner) {
    carContext.getCarService(AppManager::class.java).setSurfaceCallback(renderer)
    StatusClient.start(carContext)
    StatusClient.addListener(onState)
  }

  override fun onDestroy(owner: LifecycleOwner) {
    StatusClient.removeListener(onState)
  }

  override fun onGetTemplate(): Template {
    val s = shown ?: StatusClient.state
    val setUp = Prefs.dongle(carContext) != null || Prefs.host(carContext) != null
    val title = if (!setUp) "Log in op je telefoon om je comma te kiezen" else s.limitLine()
    val text = listOfNotNull(s.aheadLine(), s.statusLine()).joinToString("\n")
    val info = MessageInfo.Builder(title).apply { if (text.isNotEmpty()) setText(text) }.build()
    return NavigationTemplate.Builder()
      .setNavigationInfo(info)
      .setActionStrip(ActionStrip.Builder().addAction(Action.Builder().setTitle("Europilot").build()).build())
      .build()
  }
}
