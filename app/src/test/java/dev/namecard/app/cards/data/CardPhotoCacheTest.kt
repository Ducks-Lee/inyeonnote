package dev.namecard.app.cards.data

import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.ui.FakeCardRepository
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CardPhotoCacheTest {
    private val repo = FakeCardRepository()

    @Test
    fun downloads_once_per_photo_id() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k")
        repo.setPhoto("c1", byteArrayOf(7))
        val cache = CardPhotoCache(repo)
        assertArrayEquals(byteArrayOf(7), cache.get("c1", "p1"))
        assertArrayEquals(byteArrayOf(7), cache.get("c1", "p1"))
        assertEquals(1, repo.photoCalls)
        // 사진을 바꾸면 번호가 바뀌어 새로 받는다
        repo.setPhoto("c1", byteArrayOf(8))
        assertArrayEquals(byteArrayOf(8), cache.get("c1", "p2"))
        assertEquals(2, repo.photoCalls)
    }

    @Test
    fun photo_replaced_before_download_is_cached_under_actual_id() = runTest {
        // 화면은 명함 정보에서 p1을 봤지만, 받기 전에 다른 기기에서 p2로 바꿨다
        repo.create(CardFields(name = "김민수"), emptyList(), "k")
        repo.setPhoto("c1", byteArrayOf(7))
        repo.replacePhotoElsewhere("c1", byteArrayOf(8))
        val cache = CardPhotoCache(repo)
        assertArrayEquals(byteArrayOf(8), cache.get("c1", "p1"))
        assertArrayEquals(byteArrayOf(8), cache.get("c1", "p2")) // 실제 번호로 들어가 있어 다시 받지 않는다
        assertEquals(1, repo.photoCalls)
        cache.get("c1", "p1") // p1 칸에는 넣지 않았으므로 다시 묻는다
        assertEquals(2, repo.photoCalls)
    }

    @Test
    fun missing_or_failed_photo_is_null_and_not_cached() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k")
        val cache = CardPhotoCache(repo)
        assertNull(cache.get("c1", "gone"))
        repo.nextError = CardError.Server(500, "오류")
        assertNull(cache.get("c1", "gone"))
        assertEquals(2, repo.photoCalls)
    }

    @Test
    fun keeps_only_recent_entries() = runTest {
        val cache = CardPhotoCache(repo, maxEntries = 2)
        cache.put("a", byteArrayOf(1))
        cache.put("b", byteArrayOf(2))
        cache.get("x", "a") // a를 최근에 씀
        cache.put("c", byteArrayOf(3)) // 가장 오래 안 쓴 b가 빠진다
        assertArrayEquals(byteArrayOf(1), cache.get("x", "a"))
        assertArrayEquals(byteArrayOf(3), cache.get("x", "c"))
        assertNull(cache.get("x", "b"))
        cache.clear()
        assertNull(cache.get("x", "a"))
    }
}
