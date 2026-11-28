package dev.namecard.app.shared

import org.junit.Assert.assertEquals
import org.junit.Test

class KoreanParticleTest {
    @Test
    fun picks_particle_by_final_consonant() {
        assertEquals("동창을", withObjectParticle("동창"))
        assertEquals("거래처를", withObjectParticle("거래처"))
        assertEquals("친인척을", withObjectParticle("친인척"))
        assertEquals("파트너를", withObjectParticle("파트너"))
    }

    @Test
    fun non_korean_ending_gets_both_forms() {
        assertEquals("ABC을(를)", withObjectParticle("ABC"))
        assertEquals("", withObjectParticle(""))
    }
}
