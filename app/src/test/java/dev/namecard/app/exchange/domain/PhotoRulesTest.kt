package dev.namecard.app.exchange.domain

import org.junit.Assert.assertEquals
import org.junit.Test

class PhotoRulesTest {
    @Test
    fun crop_takes_the_center_square() {
        assertEquals(SquareCrop(500, 0, 3000), squareCrop(4000, 3000))
        assertEquals(SquareCrop(0, 150, 600), squareCrop(600, 900))
        assertEquals(SquareCrop(0, 0, 512), squareCrop(512, 512))
    }

    @Test
    fun sample_size_keeps_short_edge_at_least_512() {
        assertEquals(4, sampleSizeFor(4000, 3000)) // 3000/4 = 750 >= 512, 3000/8 = 375 < 512
        assertEquals(1, sampleSizeFor(800, 600))
        assertEquals(1, sampleSizeFor(300, 200)) // 작은 사진은 줄이지 않는다
        assertEquals(2, sampleSizeFor(1024, 1024))
    }

    @Test
    fun final_edge_never_enlarges() {
        assertEquals(PHOTO_EDGE, finalEdge(3000))
        assertEquals(200, finalEdge(200))
    }
}
