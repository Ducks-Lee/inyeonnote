package dev.namecard.app.experiment.nfc

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.random.Random

class NfcAlternationTest {
    @Test
    fun `역할은 번갈아 바뀌고 바뀐 횟수를 센다`() {
        val alt = NfcAlternation(Random(1))
        val roles = List(6) { alt.next()!!.role }
        roles.zipWithNext().forEach { (a, b) -> assertNotEquals(a, b) }
        assertEquals(5, alt.switches)
    }

    @Test
    fun `구간 길이는 역할마다 정한 범위 안이다`() {
        val alt = NfcAlternation(Random(7), readerMs = 200L..500L, cardMs = 300L..700L)
        repeat(200) {
            val phase = alt.next()!!
            val range = if (phase.role == NfcRole.READER) 200L..500L else 300L..700L
            assertTrue("${phase.durationMs}", phase.durationMs in range)
        }
    }

    @Test
    fun `첫 역할은 무작위라 두 역할이 모두 나온다`() {
        val firsts = (0 until 50).map { NfcAlternation(Random(it)).next()!!.role }.toSet()
        assertEquals(setOf(NfcRole.READER, NfcRole.CARD), firsts)
    }

    @Test
    fun `성공하면 멈추고 같은 시도의 두 번째 결과는 버린다`() {
        val alt = NfcAlternation(Random(3))
        alt.next()
        assertTrue(alt.succeed(1000))
        assertFalse(alt.succeed(1100))
        assertFalse(alt.fail())
        assertNull(alt.next())
    }

    @Test
    fun `닿기 전에는 끝나지 않고 닿은 뒤 정한 시간이 지나면 실패할 때다`() {
        val alt = NfcAlternation(Random(3), trialTimeoutMs = 3000)
        assertFalse(alt.expired(1_000_000))
        assertNull(alt.untilExpiry(1_000_000))
        assertTrue(alt.touched(5000))
        assertFalse(alt.touched(5100)) // 같은 시도의 두 번째 접촉은 첫 접촉 시각을 바꾸지 않는다
        assertEquals(400L, alt.sinceContact(5400))
        assertEquals(2600L, alt.untilExpiry(5400))
        assertFalse(alt.expired(7999))
        assertTrue(alt.expired(8000))
        assertTrue(alt.fail())
        assertFalse(alt.expired(9000))
        assertNull(alt.next())
    }

    @Test
    fun `접촉 신호 없이 바로 성공하면 성공 순간을 접촉으로 본다`() {
        val alt = NfcAlternation(Random(3))
        assertTrue(alt.succeed(2000))
        assertEquals(0L, alt.sinceContact(2000))
    }

    @Test
    fun `다시 시작하면 처음부터 센다`() {
        val alt = NfcAlternation(Random(3))
        repeat(4) { alt.next() }
        alt.touched(10)
        alt.succeed(20)
        alt.restart()
        assertFalse(alt.finished)
        assertEquals(0, alt.switches)
        assertNull(alt.sinceContact(30))
        alt.next()
        assertEquals(0, alt.switches)
    }

    @Test
    fun `기록 한 줄 형식`() {
        assertEquals("실험 시작 시도=2", NfcExperimentLog.started(2))
        assertEquals("실험 접촉 시도=2 길=카드", NfcExperimentLog.touched(2, NfcExperimentPath.CARD))
        assertEquals(
            "실험 성공 시도=3 길=읽기 접촉후=812ms 바뀜=2 양쪽=아니오",
            NfcExperimentLog.success(3, NfcExperimentPath.READ, 812, 2, bothWays = false),
        )
        assertEquals("실험 실패 시도=4 접촉후=3000ms 바뀜=6", NfcExperimentLog.failure(4, 3000, 6))
        assertEquals("실험 가로챔 시도=1", NfcExperimentLog.dispatched(1))
    }
}
