package eu.europilot.car

import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import androidx.car.app.CarContext
import androidx.car.app.SurfaceCallback
import androidx.car.app.SurfaceContainer

/**
 * Draws on the navigation surface: a speed-limit roundel in the stable area, or a grey
 * "geen verbinding" roundel. Static -- no animation (quality rule SA-1).
 */
class HudRenderer(private val carContext: CarContext) : SurfaceCallback {
  private var container: SurfaceContainer? = null
  private var stable: Rect? = null
  private var last: HudState = HudState.DISCONNECTED

  private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(200, 16, 46); style = Paint.Style.STROKE }
  private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE }
  private val grey = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(120, 120, 120); style = Paint.Style.STROKE }
  private val number = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.BLACK; textAlign = Paint.Align.CENTER; isFakeBoldText = true }
  private val small = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; textAlign = Paint.Align.CENTER }

  override fun onSurfaceAvailable(c: SurfaceContainer) { container = c; draw() }
  override fun onSurfaceDestroyed(c: SurfaceContainer) { container = null }
  override fun onStableAreaChanged(r: Rect) { stable = r; draw() }
  override fun onVisibleAreaChanged(r: Rect) { if (stable == null) { stable = r; draw() } }

  fun render(s: HudState) { last = s; draw() }

  @Synchronized private fun draw() {
    val c = container ?: return
    val surface = c.surface ?: return
    val canvas = try { surface.lockCanvas(null) } catch (e: Exception) { return }
    try {
      val dpi = c.dpi.toFloat()
      val dp = dpi / 160f
      canvas.drawColor(Color.rgb(24, 26, 30))
      val area = stable ?: Rect(0, 0, c.width, c.height)
      val r = 56 * dp
      val cx = area.right - r - 24 * dp
      val cy = area.top + r + 24 * dp
      val kmh = last.limitKmh
      if (last.connected && kmh != null) {
        canvas.drawCircle(cx, cy, r, fill)
        ring.strokeWidth = r * 0.22f
        canvas.drawCircle(cx, cy, r - ring.strokeWidth / 2, ring)
        number.textSize = r * (if (kmh >= 100) 0.72f else 0.9f)
        canvas.drawText(kmh.toString(), cx, cy + number.textSize * 0.35f, number)
        last.limitSource?.let { small.textSize = 24 * dp; canvas.drawText(it, cx, cy + r + 30 * dp, small) }
      } else {
        grey.strokeWidth = r * 0.12f
        canvas.drawCircle(cx, cy, r - grey.strokeWidth / 2, grey)
        small.textSize = 24 * dp
        canvas.drawText(if (last.connected) "?" else "geen", cx, cy, small)
        if (!last.connected) canvas.drawText("verbinding", cx, cy + 28 * dp, small)
      }
    } finally {
      surface.unlockCanvasAndPost(canvas)
    }
  }
}
