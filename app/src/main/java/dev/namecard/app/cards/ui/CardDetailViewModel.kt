package dev.namecard.app.cards.ui

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.MergeCandidate
import dev.namecard.app.cards.domain.MergeRecord
import dev.namecard.app.cards.domain.Note
import dev.namecard.app.cards.domain.NoteDraft
import dev.namecard.app.cards.domain.RequestKeys
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.UUID

// 화면 계층: 명함 상세 화면의 상태. 메모 목록의 추가·수정·삭제도 여기서 한다.

/** 메모 입력 창. noteId가 null이면 새 메모. */
data class NoteEditor(
    val noteId: String? = null,
    val version: Int? = null, // 고칠 메모의 마지막으로 받은 판 번호
    val text: String = "",
    val error: String? = null,
    val saving: Boolean = false,
    /** 다른 곳에서 먼저 고친 최신 내용. 충돌 뒤 다시 저장하기 전에 사용자가 확인하도록 창 안에 보여 준다. */
    val latestText: String? = null,
)

data class CardDetailState(
    val loading: Boolean = false,
    val card: Card? = null,
    val error: String? = null,
    val busy: Boolean = false,
    val deleted: Boolean = false,
    val editor: NoteEditor? = null,
    /** 메모 작업 결과 안내(예: 다른 곳에서 먼저 고쳐 최신 내용을 다시 불러옴). */
    val noteMessage: String? = null,
    /** 같은 사람으로 보이는 명함 후보. null이면 후보 창을 닫은 상태. */
    val candidates: List<MergeCandidate>? = null,
    val candidatesLoading: Boolean = false,
    /** 이 명함으로 합친 기록 중 아직 되돌릴 수 있는 것. */
    val mergeRecords: List<MergeRecord> = emptyList(),
    /** 합치기·되돌리기 결과 안내. */
    val mergeMessage: String? = null,
    /** 합친 기록을 불러오지 못한 이유. 되돌리기 결과 안내를 덮지 않게 따로 둔다. */
    val mergeRecordsError: String? = null,
    /** 사진을 올리거나 지우는 중. */
    val photoBusy: Boolean = false,
    /** 사진 작업 결과 안내(성공) 또는 실패 이유. */
    val photoMessage: String? = null,
    val photoError: String? = null,
)

/**
 * askMerge: 새 명함을 저장한 직후 들어왔으면 true. 같은 사람으로 보이는 명함이 있을 때만 후보 창을 띄운다.
 * 이 화면 상태가 살아 있는 동안 한 번만 묻는다(화면을 돌려도 다시 묻지 않는다).
 */
class CardDetailViewModel(
    private val id: String,
    private val repository: CardRepository,
    askMerge: Boolean = false,
    /** 다른 앱에서 [보내기]로 받은 글. 있으면 메모 추가 창을 이 글로 채워 연다(저장은 사용자가 누른다). */
    incomingNote: String? = null,
    /** 받은 글을 아직 저장하거나 취소하지 않았으면 여기에 남겨, 앱이 되살아나도 이어서 쓰게 한다. */
    private val savedState: SavedStateHandle = SavedStateHandle(),
    newKey: () -> String = { UUID.randomUUID().toString() },
) : ViewModel() {
    private val _state = MutableStateFlow(CardDetailState())
    val state: StateFlow<CardDetailState> = _state

    // 메모 추가 요청 번호. 응답을 못 받아 다시 누르면 같은 번호로 보내 메모가 두 개 생기지 않게 한다.
    private val noteKeys = RequestKeys(newKey = newKey)
    // 되돌리기 요청 번호. 같은 기록을 다시 되돌리면 같은 번호로 보낸다.
    private val undoKeys = RequestKeys(newKey = newKey)

    init {
        if (askMerge) findCandidates(auto = true)
        if (incomingNote != null) savedState[INCOMING_NOTE] = incomingNote
        savedState.get<String>(INCOMING_NOTE)?.let { text -> _state.update { it.copy(editor = NoteEditor(text = text)) } }
    }

    /** 화면에 들어올 때마다 부른다(수정하고 돌아온 경우 포함). */
    private var refreshJob: Job? = null
    private var photoChanges = 0 // 이 화면에서 사진을 바꾸거나 지운 횟수

    /**
     * 서버에서 명함을 다시 받는다. 화면에 돌아올 때마다 불리므로(상대가 사진을 거둬 갔을 수 있다) 받는 중이면 겹쳐 부르지 않는다.
     * 사진을 올리거나 지우는 중에는 부르지 않는다. 받는 사이에 사진을 바꿨다면 받은 명함의 예전 사진 번호를 쓰지 않는다.
     */
    fun refresh() {
        if (refreshJob?.isActive == true || _state.value.photoBusy) return
        _state.update { it.copy(loading = true, error = null) }
        val changesAtStart = photoChanges
        refreshJob = viewModelScope.launch {
            try {
                val fetched = repository.get(id)
                _state.update {
                    val card = if (photoChanges == changesAtStart) fetched else fetched.copy(photoId = it.card?.photoId)
                    it.copy(loading = false, card = card)
                }
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, error = e.message) }
                return@launch
            }
            loadMergeRecords()
        }
    }

    // 되돌리기 버튼에 쓸 기록. 불러오지 못하면 버튼만 숨기고 이유를 알린다(명함 내용은 그대로 보인다).
    private suspend fun loadMergeRecords() {
        try {
            val records = repository.undoableMerges(id)
            _state.update { it.copy(mergeRecords = records, mergeRecordsError = null) }
        } catch (e: CardError) {
            _state.update { it.copy(mergeRecords = emptyList(), mergeRecordsError = "합친 기록을 불러오지 못했습니다: ${e.message}") }
        }
    }

    // --- 명함 사진 ---

    /**
     * 사용자가 고른 사진을 붙이거나 바꾼다. prepare는 고른 그림을 정사각형 JPEG로 만든다(화면 스레드 밖에서).
     * 교환으로 받은 사진을 바꾸면 이제 사용자가 붙인 사진이 되어, 보낸 사람이 사진을 바꿔도 지워지지 않는다.
     */
    fun changePhoto(prepare: suspend () -> ByteArray) {
        if (_state.value.card == null || _state.value.photoBusy) return
        _state.update { it.copy(photoBusy = true, photoMessage = null, photoError = null) }
        viewModelScope.launch {
            try {
                val jpeg = prepare()
                val photoId = repository.setPhoto(id, jpeg)
                photoChanges++
                _state.update {
                    val message = if (it.card?.photoId == null) "사진을 붙였습니다" else "사진을 바꿨습니다"
                    it.copy(photoBusy = false, card = it.card?.copy(photoId = photoId), photoMessage = message)
                }
            } catch (e: CardError) {
                _state.update { it.copy(photoBusy = false, photoError = e.message) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                // 고른 그림을 읽지 못한 경우(공용 사진 줄이기 코드의 오류)
                _state.update { it.copy(photoBusy = false, photoError = e.message ?: "사진을 읽을 수 없습니다") }
            }
        }
    }

    fun removePhoto() {
        if (_state.value.card?.photoId == null || _state.value.photoBusy) return
        _state.update { it.copy(photoBusy = true, photoMessage = null, photoError = null) }
        viewModelScope.launch {
            try {
                repository.deletePhoto(id)
                photoChanges++
                _state.update { it.copy(photoBusy = false, card = it.card?.copy(photoId = null), photoMessage = "사진을 지웠습니다") }
            } catch (e: CardError) {
                _state.update { it.copy(photoBusy = false, photoError = e.message) }
            }
        }
    }

    // --- 합치기 ---

    /**
     * 같은 사람으로 보이는 명함을 찾는다. auto(새 명함 저장 직후)면 후보가 없거나 찾지 못했을 때 조용히 넘어간다.
     * 저장은 이미 끝났으므로 후보 찾기가 실패해도 방금 저장한 명함은 남는다.
     */
    fun findCandidates(auto: Boolean = false) {
        if (_state.value.candidatesLoading) return
        _state.update { it.copy(candidatesLoading = true, mergeMessage = null) }
        viewModelScope.launch {
            try {
                val found = repository.mergeCandidates(id)
                _state.update {
                    when {
                        found.isNotEmpty() -> it.copy(candidatesLoading = false, candidates = found)
                        auto -> it.copy(candidatesLoading = false)
                        else -> it.copy(candidatesLoading = false, mergeMessage = "같은 사람으로 보이는 명함이 없습니다.")
                    }
                }
            } catch (e: CardError) {
                _state.update {
                    if (auto) it.copy(candidatesLoading = false)
                    else it.copy(candidatesLoading = false, mergeMessage = "후보를 찾지 못했습니다: ${e.message}")
                }
            }
        }
    }

    /** 후보 창을 닫는다("따로 두기"). */
    fun dismissCandidates() = _state.update { it.copy(candidates = null) }

    fun undoMerge(record: MergeRecord) {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true, mergeMessage = null) }
        viewModelScope.launch {
            try {
                val result = repository.undoMerge(record.mergeId, undoKeys.forAction(listOf("undo", record.mergeId)))
                undoKeys.clear()
                val restoredName = result.restored.fields.nameWithCompany.ifBlank { "이름 없는 명함" }
                val message = buildString {
                    append("합치기를 되돌렸습니다. \"$restoredName\" 명함을 다시 만들었습니다.")
                    if (!result.targetFieldsRestored) append(" 합친 뒤 이 명함을 고친 적이 있어 이 명함의 칸 값은 그대로 두었습니다.")
                }
                _state.update { it.copy(busy = false, card = result.target, mergeMessage = message) }
            } catch (e: CardError.MergeUndoUnavailable) {
                _state.update { it.copy(busy = false, mergeMessage = e.message) }
            } catch (e: CardError.NotFound) {
                _state.update { it.copy(busy = false, mergeMessage = "합친 기록을 찾을 수 없습니다. 기한이 지나 정리됐을 수 있습니다.") }
            } catch (e: CardError) {
                _state.update { it.copy(busy = false, mergeMessage = e.message) }
                return@launch
            }
            loadMergeRecords()
        }
    }

    fun delete() {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true, error = null) }
        viewModelScope.launch {
            try {
                repository.delete(id)
                _state.update { it.copy(busy = false, deleted = true) }
            } catch (e: CardError.NotFound) {
                // 이미 지워졌으면 지운 것과 같다
                _state.update { it.copy(busy = false, deleted = true) }
            } catch (e: CardError) {
                _state.update { it.copy(busy = false, error = e.message) }
            }
        }
    }

    // --- 메모 ---

    fun startAddNote() {
        forgetIncoming()
        _state.update { it.copy(editor = NoteEditor(), noteMessage = null) }
    }

    fun startEditNote(note: Note) {
        forgetIncoming()
        _state.update { it.copy(editor = NoteEditor(note.id, note.version, note.text), noteMessage = null) }
    }

    // 받은 글은 저장하거나 취소하거나 다른 메모 창을 열면 더는 되살리지 않는다
    private fun forgetIncoming() {
        savedState.remove<String>(INCOMING_NOTE)
    }

    fun changeNoteText(text: String) = _state.update { s -> s.copy(editor = s.editor?.copy(text = text, error = null)) }

    fun cancelNote() {
        if (_state.value.editor?.saving == true) return // 저장 중에는 닫지 않는다
        forgetIncoming()
        _state.update { it.copy(editor = null) }
    }

    fun saveNote() {
        val editor = _state.value.editor ?: return
        if (editor.saving || _state.value.busy) return
        val text = editor.text.trim()
        _state.update { it.copy(editor = editor.copy(text = text, saving = true, error = null)) }
        viewModelScope.launch {
            try {
                val saved = if (editor.noteId == null) {
                    val draft = NoteDraft(text)
                    repository.addNote(id, draft, noteKeys.forNote(id, draft)).also { noteKeys.clear() }
                } else {
                    repository.updateNote(id, editor.noteId, text, checkNotNull(editor.version))
                }
                forgetIncoming()
                val cardShown = _state.value.card != null
                _state.update { s -> s.copy(editor = null, card = s.card?.withNote(saved)) }
                // 명함을 불러오기 전에 저장했으면(다른 앱에서 받은 글) 저장한 메모가 보이도록 다시 불러온다
                if (!cardShown) refresh()
            } catch (e: CardError.Invalid) {
                val message = e.problems.firstOrNull()?.message ?: e.message
                _state.update { s -> s.copy(editor = s.editor?.copy(saving = false, error = message)) }
            } catch (e: CardError.ChangedElsewhere) {
                // 입력하던 내용은 창에 남기고, 최신 판 번호를 받아 다시 저장할 수 있게 한다
                _state.update { s ->
                    s.copy(editor = s.editor?.copy(saving = false, error = "다른 곳에서 이 메모를 먼저 고쳤습니다. 최신 내용을 확인한 뒤 다시 저장하세요."))
                }
                editor.noteId?.let(::reloadForEditor)
            } catch (e: CardError.NotFound) {
                // 명함이나 메모가 그사이 지워졌다
                forgetIncoming()
                _state.update { it.copy(editor = null, noteMessage = e.message) }
                refresh()
            } catch (e: CardError) {
                _state.update { s -> s.copy(editor = s.editor?.copy(saving = false, error = e.message)) }
            }
        }
    }

    fun deleteNote(noteId: String) {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true, noteMessage = null) }
        viewModelScope.launch {
            try {
                repository.deleteNote(id, noteId)
                _state.update { s -> s.copy(busy = false, card = s.card?.let { c -> c.copy(notes = c.notes.filter { it.id != noteId }) }) }
            } catch (e: CardError.NotFound) {
                _state.update { it.copy(busy = false) }
                refresh() // 이미 지워졌으면 최신 목록을 보여 준다
            } catch (e: CardError) {
                _state.update { it.copy(busy = false, noteMessage = e.message) }
            }
        }
    }

    // 충돌 뒤: 명함을 다시 불러오고, 고치던 메모의 판 번호와 최신 내용을 창에 넣는다.
    // 그사이 사용자가 창을 닫거나 다른 메모 창을 열었으면 창은 건드리지 않는다.
    private fun reloadForEditor(noteId: String) = viewModelScope.launch {
        try {
            val card = repository.get(id)
            _state.update { s ->
                val editor = s.editor?.takeIf { it.noteId == noteId }
                    ?: return@update s.copy(card = card)
                val latest = card.notes.firstOrNull { it.id == noteId }
                if (latest == null) {
                    s.copy(card = card, editor = null, noteMessage = "메모가 다른 곳에서 지워졌습니다.")
                } else {
                    s.copy(card = card, editor = editor.copy(version = latest.version, latestText = latest.text))
                }
            }
        } catch (e: CardError) {
            _state.update { it.copy(noteMessage = e.message) }
        }
    }
}

private const val INCOMING_NOTE = "incomingNote"

// 저장한 메모를 목록에 반영한다. 새 메모는 끝에 붙이고, 고친 메모는 자리를 지킨다.
private fun Card.withNote(note: Note): Card =
    if (notes.any { it.id == note.id }) copy(notes = notes.map { if (it.id == note.id) note else it })
    else copy(notes = notes + note)
