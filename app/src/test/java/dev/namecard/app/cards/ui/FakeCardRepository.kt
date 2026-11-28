package dev.namecard.app.cards.ui

import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardPhotoData
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.MergeCandidate
import dev.namecard.app.cards.domain.MergeRecord
import dev.namecard.app.cards.domain.MergeRequest
import dev.namecard.app.cards.domain.MergeResult
import dev.namecard.app.cards.domain.UndoResult
import dev.namecard.app.cards.domain.Note
import dev.namecard.app.cards.domain.NoteDraft
import java.time.Instant

/** 가짜 저장소: 다음에 던질 오류를 정해 두고, 받은 요청을 기록한다. */
internal class FakeCardRepository : CardRepository {
    val cards = mutableMapOf<String, Card>()
    val createKeys = mutableListOf<String>()
    val createNotes = mutableListOf<List<NoteDraft>>()
    val updates = mutableListOf<CardChanges>()
    val updateVersions = mutableListOf<Int>()
    val noteKeys = mutableListOf<String>()
    val noteUpdateVersions = mutableListOf<Int>()
    var nextError: CardError? = null
    /** get 직전에 한 번 부른다. 응답이 늦게 오는 상황을 만들 때 쓴다. */
    var beforeGet: (suspend () -> Unit)? = null
    private var noteCount = 0
    private val t0 = Instant.parse("2026-11-28T00:00:00Z")

    private fun failIfSet() {
        nextError?.let { nextError = null; throw it }
    }

    override suspend fun list() = cards.values.toList().also { failIfSet() }
    override suspend fun get(id: String): Card {
        beforeGet?.let { beforeGet = null; it() }
        failIfSet()
        return cards[id] ?: throw CardError.NotFound("없음")
    }

    override suspend fun create(fields: CardFields, notes: List<NoteDraft>, requestKey: String): Card {
        createKeys += requestKey
        createNotes += notes
        failIfSet()
        val id = "c${cards.size + 1}"
        return Card(id, fields, 1, notes.map { newNote(it) }).also { cards[it.id] = it }
    }

    override suspend fun update(id: String, changes: CardChanges, expectedVersion: Int): Card {
        updates += changes
        updateVersions += expectedVersion
        failIfSet()
        val old = cards.getValue(id)
        if (old.version != expectedVersion) throw CardError.ChangedElsewhere("먼저 고침")
        var f = old.fields
        changes.text.forEach { (k, v) -> f = f.with(k, v) }
        changes.phones?.let { f = f.copy(phones = it) }
        return old.copy(fields = f, version = old.version + 1).also { cards[id] = it }
    }

    override suspend fun delete(id: String) { failIfSet(); cards.remove(id) }

    override suspend fun addNote(cardId: String, draft: NoteDraft, requestKey: String): Note {
        noteKeys += requestKey
        failIfSet()
        val card = cards[cardId] ?: throw CardError.NotFound("없음")
        return newNote(draft).also { cards[cardId] = card.copy(notes = card.notes + it) }
    }

    override suspend fun updateNote(cardId: String, noteId: String, text: String, expectedVersion: Int): Note {
        noteUpdateVersions += expectedVersion
        failIfSet()
        val card = cards[cardId] ?: throw CardError.NotFound("없음")
        val old = card.notes.firstOrNull { it.id == noteId } ?: throw CardError.NotFound("메모 없음")
        if (old.version != expectedVersion) throw CardError.ChangedElsewhere("먼저 고침")
        val updated = old.copy(text = text, version = old.version + 1, updatedAt = old.updatedAt.plusSeconds(60))
        cards[cardId] = card.copy(notes = card.notes.map { if (it.id == noteId) updated else it })
        return updated
    }

    override suspend fun deleteNote(cardId: String, noteId: String) {
        failIfSet()
        val card = cards[cardId] ?: throw CardError.NotFound("없음")
        if (card.notes.none { it.id == noteId }) throw CardError.NotFound("메모 없음")
        cards[cardId] = card.copy(notes = card.notes.filter { it.id != noteId })
    }

    // --- 합치기: 서버 규칙을 흉내 내지 않고, 정해 둔 답을 돌려주며 받은 요청을 기록한다 ---
    val candidates = mutableMapOf<String, List<MergeCandidate>>()
    val records = mutableMapOf<String, List<MergeRecord>>()
    val mergeRequests = mutableListOf<MergeRequest>()
    val mergeKeys = mutableListOf<String>()
    val undoKeys = mutableListOf<String>()
    var mergeResult: ((MergeRequest) -> MergeResult)? = null
    var undoResult: ((String) -> UndoResult)? = null
    /** undoableMerges 직전에 한 번 부른다. 기록 확인이 늦게 끝나는 상황을 만들 때 쓴다. */
    var beforeUndoableMerges: (suspend () -> Unit)? = null
    /** undoableMerges에서 한 번 던질 오류(다른 요청의 nextError와 섞이지 않게 따로 둔다). */
    var undoableMergesError: CardError? = null

    override suspend fun mergeCandidates(cardId: String): List<MergeCandidate> {
        failIfSet()
        return candidates[cardId].orEmpty()
    }

    override suspend fun merge(request: MergeRequest, requestKey: String): MergeResult {
        mergeRequests += request
        mergeKeys += requestKey
        failIfSet()
        return checkNotNull(mergeResult) { "mergeResult를 정하지 않음" }(request)
    }

    override suspend fun undoMerge(mergeId: String, requestKey: String): UndoResult {
        undoKeys += requestKey
        failIfSet()
        return checkNotNull(undoResult) { "undoResult를 정하지 않음" }(mergeId)
    }

    override suspend fun undoableMerges(cardId: String): List<MergeRecord> {
        beforeUndoableMerges?.let { beforeUndoableMerges = null; it() }
        undoableMergesError?.let { undoableMergesError = null; throw it }
        failIfSet()
        return records[cardId].orEmpty()
    }

    // --- 명함 사진 ---
    val photos = mutableMapOf<String, ByteArray>()
    var photoCalls = 0
    private var photoCount = 0

    override suspend fun photo(cardId: String): CardPhotoData? {
        photoCalls++
        failIfSet()
        val jpeg = photos[cardId] ?: return null
        return CardPhotoData(cards[cardId]?.photoId, jpeg)
    }

    /** 다른 기기에서 사진을 바꾼 상황을 만든다. */
    fun replacePhotoElsewhere(cardId: String, jpeg: ByteArray): String {
        val photoId = "p${++photoCount}"
        photos[cardId] = jpeg
        cards[cardId] = cards.getValue(cardId).copy(photoId = photoId)
        return photoId
    }

    override suspend fun setPhoto(cardId: String, jpeg: ByteArray): String {
        failIfSet()
        val card = cards[cardId] ?: throw CardError.NotFound("없음")
        val photoId = "p${++photoCount}"
        photos[cardId] = jpeg
        cards[cardId] = card.copy(photoId = photoId)
        return photoId
    }

    override suspend fun deletePhoto(cardId: String) {
        failIfSet()
        val card = cards[cardId] ?: throw CardError.NotFound("없음")
        photos.remove(cardId)
        cards[cardId] = card.copy(photoId = null)
    }

    /** 다른 기기에서 메모를 고친 상황을 만든다. */
    fun editNoteElsewhere(cardId: String, noteId: String, text: String) {
        val card = cards.getValue(cardId)
        cards[cardId] = card.copy(notes = card.notes.map { if (it.id == noteId) it.copy(text = text, version = it.version + 1) else it })
    }

    private fun newNote(draft: NoteDraft) = Note("n${++noteCount}", draft.text, draft.source, t0, t0, 1)
}
