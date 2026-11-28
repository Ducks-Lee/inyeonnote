package dev.namecard.app.cards.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.ByteArrayInputStream

class ImageSizeTest {
    private fun stream() = ByteArrayInputStream(byteArrayOf(1, 2, 3))

    @Test
    fun size_is_judged_by_dimensions_not_by_returned_bitmap() {
        // 크기만 읽는 방식은 성공해도 사진 대신 null을 돌려준다. 크기가 있으면 성공이다
        assertEquals(4000 to 3000, imageSize({ stream() }) { 4000 to 3000 })
    }

    @Test
    fun stream_that_cannot_open_fails() {
        val e = assertThrows(IllegalArgumentException::class.java) { imageSize({ null }) { 1 to 1 } }
        assertEquals("사진을 열 수 없습니다", e.message)
    }

    @Test
    fun unreadable_image_fails() {
        // 사진이 아니면 크기가 -1로 남는다
        val e = assertThrows(IllegalArgumentException::class.java) { imageSize({ stream() }) { -1 to -1 } }
        assertEquals("사진을 읽을 수 없습니다", e.message)
    }

    @Test
    fun stream_is_closed() {
        var closed = false
        val s = object : ByteArrayInputStream(byteArrayOf(1)) {
            override fun close() { closed = true }
        }
        imageSize({ s }) { 10 to 10 }
        assertEquals(true, closed)
    }
}
