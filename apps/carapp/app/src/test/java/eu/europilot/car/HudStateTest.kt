package eu.europilot.car

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class HudStateTest {
  private val full = """{"schema":1,"speed_limit":{"ok":true,"kmh":50,"source":"NDW"},
    "ahead":{"ok":true,"next":{"kind":"roundabout","distance_m":124,"detail":"mini"}},
    "openpilot":{"ok":true,"engaged":true,"alert":null}}"""

  @Test fun parsesAFullSnapshot() {
    val s = HudState.parse(full)
    assertEquals("50 km/u · NDW", s.limitLine())
    assertEquals("Rotonde over 120 m", s.aheadLine())
    assertEquals("openpilot actief", s.statusLine())
  }

  @Test fun notOkBlocksStayEmpty() {
    val s = HudState.parse("""{"schema":1,"speed_limit":{"ok":false,"kmh":null,"source":null},
      "ahead":{"ok":false,"next":null},"openpilot":{"ok":false,"engaged":null,"alert":null}}""")
    assertTrue(s.connected)
    assertEquals("Maximumsnelheid onbekend", s.limitLine())
    assertNull(s.aheadLine())
    assertNull(s.statusLine())
  }

  @Test fun malformedStartingOrOtherSchemaIsDisconnected() {
    for (j in listOf("nonsense", """{"schema":1,"starting":true}""", """{"schema":2}""",
                     """{"schema":1,"error":"snapshot failed"}""")) {
      assertEquals(j, "Geen verbinding met de comma", HudState.parse(j).limitLine())
    }
  }

  @Test fun alertWinsOverEngagedText() {
    val s = HudState.parse(full.replace("\"alert\":null", "\"alert\":\"Neem het stuur over\""))
    assertEquals("Neem het stuur over", s.statusLine())
  }

  @Test fun staleAfterThresholdAndBeforeFirstEvent() {
    assertTrue(HudState.isStale(0, 10_000))
    assertFalse(HudState.isStale(10_000, 10_000 + HudState.STALE_MS))
    assertTrue(HudState.isStale(10_000, 10_001 + HudState.STALE_MS))
  }

  @Test fun distanceRounding() {
    assertEquals("0 m", distanceText(7))
    assertEquals("990 m", distanceText(999))
    assertEquals("1,2 km", distanceText(1249))
  }
}
