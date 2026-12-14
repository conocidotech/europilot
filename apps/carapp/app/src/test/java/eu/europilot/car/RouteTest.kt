package eu.europilot.car

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RouteTest {
  @Test fun localWinsWhenFresh() {
    assertEquals(Route.LOCAL, RoutePicker.pick(10_000, 10_000, 10_500))
  }

  @Test fun serverWhenLocalIsStale() {
    assertEquals(Route.SERVER, RoutePicker.pick(1_000, 9_000, 10_000))
    assertEquals(Route.SERVER, RoutePicker.pick(0, 9_000, 10_000))
  }

  @Test fun nothingWhenBothAreStale() {
    assertEquals(Route.NONE, RoutePicker.pick(0, 0, 10_000))
    assertEquals(Route.NONE, RoutePicker.pick(1_000, 10_000 - RoutePicker.SERVER_STALE_MS - 1, 10_000))
  }

  @Test fun serverDisconnectedPayloadIsNoLimit() {
    // the server's own stale answer must never show a number
    val s = HudState.parse("""{"connected":false,"age_s":12.0}""")
    assertFalse(s.connected)
    assertEquals("Geen verbinding met de comma", s.limitLine())
  }

  @Test fun serverPayloadParsesLikeTheLocalOne() {
    val s = HudState.parse("""{"connected":true,"age_s":0.4,"schema":1,
      "speed_limit":{"ok":true,"kmh":80,"source":"NDW"},
      "ahead":{"ok":true,"next":{"kind":"camera","distance_m":420,"detail":""}},
      "openpilot":{"ok":true,"engaged":true,"alert":null},"lan":["192.168.43.1"]}""")
    assertEquals("80 km/u · NDW", s.limitLine())
    assertEquals("Flitser over 420 m", s.aheadLine())
  }
}

class ServerApiTest {
  @Test fun sessionCookieFromSetCookie() {
    assertEquals("session=abc.def", ServerApi.sessionCookie(listOf("session=abc.def; path=/; Max-Age=1209600; httponly")))
    assertNull(ServerApi.sessionCookie(listOf("other=1; path=/", "session=; path=/")))
  }

  @Test fun devicesParse() {
    val d = ServerApi.parseDevices("""{"devices":[{"dongle_id":"a1","name":"Europilot","online":true},{"dongle_id":"b2","name":"","online":false}]}""")
    assertEquals(listOf(ServerApi.Device("a1", "Europilot", true), ServerApi.Device("b2", "b2", false)), d)
    assertTrue(ServerApi.parseDevices("garbage").isEmpty())
  }

  @Test fun lanOnlyPrivateIpv4() {
    assertEquals(listOf("192.168.43.1", "10.0.0.5", "172.20.1.1"),
      ServerApi.parseLan("""{"lan":["192.168.43.1","8.8.8.8","10.0.0.5","172.20.1.1","172.32.0.1","1.2.3","x"]}"""))
    assertTrue(ServerApi.parseLan("""{"connected":false}""").isEmpty())
  }
}
