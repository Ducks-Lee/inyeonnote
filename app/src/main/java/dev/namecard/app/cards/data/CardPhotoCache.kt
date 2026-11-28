package dev.namecard.app.cards.data

import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardRepository
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

// 데이터 계층: 명함 사진을 필요할 때 서버에서 받아 메모리에만 잠깐 둔다(폰 저장소에는 쓰지 않는다).
// 열쇠는 사진 번호다. 사진을 바꾸면 번호가 바뀌어 예전 그림을 다시 보이지 않는다. 앱을 끄면 사라진다.
// 받은 그림은 화면이 요청한 번호가 아니라 서버가 함께 보낸 실제 번호로 넣는다. 명함 정보를 받은 뒤
// 다른 기기에서 사진을 바꿨다면 새 그림이 오는데, 이것을 예전 번호로 넣으면 예전 번호가 틀린 그림을 가리키게 된다.

class CardPhotoCache(
    private val repository: CardRepository,
    private val maxEntries: Int = 60, // 사진 한 장은 수십 KB라 60장이면 몇 MB 안쪽이다
) {
    private val mutex = Mutex()
    private val entries = LinkedHashMap<String, ByteArray>(16, 0.75f, true) // 최근에 쓴 순서

    /**
     * 사진 번호가 photoId인 cardId 명함의 사진. 없거나 받지 못하면 null(화면은 사진 없이 보인다).
     * 그사이 사진이 바뀌어 다른 번호의 그림이 오면 그 그림을 돌려주되 실제 번호로만 넣는다.
     */
    suspend fun get(cardId: String, photoId: String): ByteArray? {
        mutex.withLock { entries[photoId] }?.let { return it }
        val photo = try {
            repository.photo(cardId)
        } catch (e: CardError) {
            null
        } ?: return null
        photo.photoId?.let { put(it, photo.jpeg) }
        return photo.jpeg
    }

    /** 방금 올린 사진처럼 이미 가진 그림을 넣는다. */
    suspend fun put(photoId: String, jpeg: ByteArray) {
        mutex.withLock {
            entries[photoId] = jpeg
            while (entries.size > maxEntries) entries.remove(entries.keys.first())
        }
    }

    /** 계정을 바꾸거나 지울 때 비운다. */
    suspend fun clear() {
        mutex.withLock { entries.clear() }
    }
}
