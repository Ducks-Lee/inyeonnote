package dev.namecard.app.cards.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.Note
import dev.namecard.app.cards.domain.NoteDraft
import dev.namecard.app.cards.domain.RequestKeys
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
)

class CardDetailViewModel(
    private val id: String,
    private val repository: CardRepository,
    newKey: () -> String = { UUID.randomUUID().toString() },
) : ViewModel() {
    private val _state = MutableStateFlow(CardDetailState())
    val state: StateFlow<CardDetailState> = _state

    // 메모 추가 요청 번호. 응답을 못 받아 다시 누르면 같은 번호로 보내 메모가 두 개 생기지 않게 한다.
    private val noteKeys = RequestKeys(newKey = newKey)

    /** 화면에 들어올 때마다 부른다(수정하고 돌아온 경우 포함). */
    fun refresh() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val card = repository.get(id)
                _state.update { it.copy(loading = false, card = card) }
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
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

    fun startAddNote() = _state.update { it.copy(editor = NoteEditor(), noteMessage = null) }

    fun startEditNote(note: Note) =
        _state.update { it.copy(editor = NoteEditor(note.id, note.version, note.text), noteMessage = null) }

    fun changeNoteText(text: String) = _state.update { s -> s.copy(editor = s.editor?.copy(text = text, error = null)) }

    fun cancelNote() {
        if (_state.value.editor?.saving == true) return // 저장 중에는 닫지 않는다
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
                _state.update { s -> s.copy(editor = null, card = s.card?.withNote(saved)) }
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

// 저장한 메모를 목록에 반영한다. 새 메모는 끝에 붙이고, 고친 메모는 자리를 지킨다.
private fun Card.withNote(note: Note): Card =
    if (notes.any { it.id == note.id }) copy(notes = notes.map { if (it.id == note.id) note else it })
    else copy(notes = notes + note)
