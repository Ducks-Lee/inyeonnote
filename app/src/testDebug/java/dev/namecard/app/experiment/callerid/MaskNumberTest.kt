package dev.namecard.app.experiment.callerid

import org.junit.Assert.assertEquals
import org.junit.Test

class MaskNumberTest {
    @Test
    fun keeps_only_last_four_digits() {
        assertEquals("번호 있음(끝 5678)", maskNumber("010-1234-5678"))
        assertEquals("번호 있음(3자리)", maskNumber("112"))
        assertEquals("번호 없음", maskNumber(null))
        assertEquals("번호 없음", maskNumber(""))
    }
}
