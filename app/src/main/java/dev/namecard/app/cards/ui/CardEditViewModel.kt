package dev.namecard.app.cards.ui

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.NoteDraft
import dev.namecard.app.cards.domain.RequestKeyMemory
import dev.namecard.app.cards.domain.RequestKeys
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.UUID

// 화면 계층: 명함 입력·수정 화면의 상태

data class CardEditState(
    val form: CardFields = CardFields(phones = listOf("")),
    /** 새 명함에 처음 붙일 메모. 이미 있는 명함의 메모는 상세 화면의 메모 목록에서 다룬다. */
    val firstNote: String = "",
    val loading: Boolean = false,
    val saving: Boolean = false,
    /** 칸별 오류. 키는 항목 이름(예: "email"), 전화번호는 "phones:0" 모양. */
    val fieldErrors: Map<String, String> = emptyMap(),
    val message: String? = null,
    /** 다른 곳에서 먼저 고쳐 저장하지 못한 상태. 다시 불러와야 한다. */
    val changedElsewhere: Boolean = false,
    /** 저장이 끝난 명함 번호. 화면은 이 값을 보고 앞 화면으로 돌아간다. */
    val savedId: String? = null,
    /** 고칠 명함을 아직 불러오지 못했다. 불러오기 전에는 입력과 저장을 막는다. */
    val loadFailed: Boolean = false,
    /** 고칠 명함이 지워졌다. 화면은 앞 화면으로 돌아간다. */
    val gone: Boolean = false,
) {
    // 저장이 끝났거나(savedId) 명함이 지워졌으면(gone) 화면이 닫히기 전이라도 다시 저장하지 않는다
    val editable: Boolean get() = !loading && !saving && !changedElsewhere && !loadFailed && savedId == null && !gone
}

fun phoneErrorKey(index: Int) = "phones:$index"

/** 처음 붙일 메모 칸의 오류 키 */
const val FIRST_NOTE_ERROR_KEY = "note"

class CardEditViewModel(
    private val cardId: String?, // null이면 새 명함
    private val repository: CardRepository,
    // 앱이 정리됐다 다시 떠도 남는 저장소. 새 명함의 입력 내용과 등록 요청 번호를 둔다.
    private val saved: SavedStateHandle = SavedStateHandle(),
    newKey: () -> String = { UUID.randomUUID().toString() },
) : ViewModel() {
    private val requestKeys = RequestKeys(SavedRequestKeyMemory(saved), newKey)

    private val _state = MutableStateFlow(
        if (cardId != null) CardEditState(loading = true)
        else CardEditState(
            form = saved.readFields(FORM) ?: CardFields(phones = listOf("")),
            firstNote = saved[NOTE] ?: "",
        ),
    )
    val state: StateFlow<CardEditState> = _state

    // 수정할 때 비교 기준이 되는 서버의 내용과 판 번호
    private var original: CardFields? = null
    private var originalVersion: Int? = null
    private var loadJob: Job? = null

    init {
        if (cardId != null) load(cardId)
    }

    /** 다른 곳에서 먼저 고쳤을 때: 입력하던 내용을 버리고 서버의 최신 내용을 다시 불러온다. */
    fun reload() {
        cardId?.let { load(it) }
    }

    private fun load(id: String) {
        if (loadJob?.isActive == true) return // 불러오는 중에 다시 누르면 무시한다
        _state.update { it.copy(loading = true, message = null) }
        loadJob = viewModelScope.launch {
            try {
                val card = repository.get(id)
                original = card.fields
                originalVersion = card.version
                _state.update { CardEditState(form = card.fields.withPhoneRow()) }
            } catch (e: CardError.NotFound) {
                _state.update { it.copy(loading = false, gone = true, message = e.message) }
            } catch (e: CardError) {
                // 충돌 뒤 다시 불러오기에 실패했으면 충돌 상태를 유지한 채 오류를 보여 준다
                _state.update { it.copy(loading = false, loadFailed = !it.changedElsewhere, message = e.message) }
            }
        }
    }

    fun change(field: CardField, value: String) = edit {
        it.copy(form = it.form.with(field, value), fieldErrors = it.fieldErrors - field.key)
    }

    fun changePhone(index: Int, value: String) = edit {
        val phones = it.form.phones.toMutableList().also { list -> list[index] = value }
        it.copy(form = it.form.copy(phones = phones), fieldErrors = it.fieldErrors - phoneErrorKey(index))
    }

    fun changeFirstNote(value: String) = edit {
        it.copy(firstNote = value, fieldErrors = it.fieldErrors - FIRST_NOTE_ERROR_KEY)
    }

    fun addPhone() = edit { it.copy(form = it.form.copy(phones = it.form.phones + "")) }

    fun removePhone(index: Int) = edit {
        val phones = it.form.phones.filterIndexed { i, _ -> i != index }.ifEmpty { listOf("") }
        // 순번이 밀리므로 전화번호 오류 표시는 모두 지운다
        it.copy(form = it.form.copy(phones = phones), fieldErrors = it.fieldErrors.filterKeys { k -> !k.startsWith("phones") })
    }

    // 입력을 바꾸고, 새 명함이면 입력 내용을 앱이 정리돼도 남는 곳에 같이 적는다
    private fun edit(change: (CardEditState) -> CardEditState) {
        _state.update(change)
        if (cardId == null) saved.writeDraft(_state.value.form, _state.value.firstNote)
    }

    fun save() {
        val current = _state.value
        if (!current.editable) return
        // 서버와 같은 정리를 먼저 해서, 서버가 알려 주는 전화번호 순번과 화면의 순번을 맞춘다
        val cleaned = current.form.normalized()
        val note = current.firstNote.trim()
        val notes = if (note.isEmpty()) emptyList() else listOf(NoteDraft(note))
        edit {
            it.copy(form = cleaned.withPhoneRow(), firstNote = note, saving = true, fieldErrors = emptyMap(), message = null)
        }
        viewModelScope.launch {
            try {
                val savedId = if (cardId == null) {
                    repository.create(cleaned, notes, requestKeys.forContent(cleaned, notes)).id
                } else {
                    // editable이면 불러오기에 성공한 것이므로 기준 내용과 판 번호가 있다
                    val changes = CardChanges.between(checkNotNull(original), cleaned)
                    if (!changes.isEmpty) repository.update(cardId, changes, checkNotNull(originalVersion))
                    cardId
                }
                if (cardId == null) listOf(FORM, NOTE, KEY, KEY_TAG).forEach { saved.remove<Any>(it) }
                _state.update { it.copy(saving = false, savedId = savedId) }
            } catch (e: CardError.Invalid) {
                val errors = e.problems.associate { p ->
                    val key = when {
                        p.phoneIndex != null -> phoneErrorKey(p.phoneIndex)
                        p.field.startsWith("notes") -> FIRST_NOTE_ERROR_KEY // "notes[0]"
                        else -> p.field
                    }
                    key to p.message
                }
                _state.update { it.copy(saving = false, fieldErrors = errors, message = e.message) }
            } catch (e: CardError.ChangedElsewhere) {
                // 안내는 화면의 충돌 카드가 한다. message는 다시 불러오기 실패를 알리는 데 쓴다
                _state.update { it.copy(saving = false, changedElsewhere = true, message = null) }
            } catch (e: CardError) {
                _state.update { it.copy(saving = false, message = e.message) }
            }
        }
    }
}

// 메모 칸을 뺀 새 저장 형식. 예전 형식("form", 메모 포함 9칸)을 잘못 읽어 메모가 전화번호로 들어가지 않게 이름을 바꿨다.
private const val FORM = "form2"
private const val NOTE = "firstNote"
private const val KEY = "requestKey"
private const val KEY_TAG = "requestKeyTag"

// 저장 상태는 안드로이드가 프로세스 사이로 넘기는데 크기 한도(약 1MB, 앱 전체 합)가 있다.
// 서버가 받는 최대 입력은 약 3,600자이므로 그보다 넉넉한 8,000자를 넘는 입력은 보관하지 않는다(메모리에만 둔다).
private const val SAVED_FORM_MAX_CHARS = 8_000

/** 등록 요청 번호와 내용 요약값을 SavedStateHandle에 기억한다. */
private class SavedRequestKeyMemory(private val saved: SavedStateHandle) : RequestKeyMemory {
    override var key: String?
        get() = saved[KEY]
        set(value) { saved[KEY] = value }
    override var contentTag: String?
        get() = saved[KEY_TAG]
        set(value) { saved[KEY_TAG] = value }
}

// SavedStateHandle에는 문자열 목록만 넣는다. 글자 항목(CardField 순서) 뒤에 전화번호를 잇는다. 처음 메모는 따로 둔다.
private fun SavedStateHandle.writeDraft(fields: CardFields, firstNote: String) {
    val list = CardField.entries.map { fields[it] } + fields.phones
    if (list.sumOf { it.length } + firstNote.length > SAVED_FORM_MAX_CHARS) {
        remove<Any>(FORM)
        remove<Any>(NOTE)
    } else {
        set(FORM, ArrayList(list))
        set(NOTE, firstNote)
    }
}

private fun SavedStateHandle.readFields(name: String): CardFields? {
    val list = get<ArrayList<String>>(name) ?: return null
    val count = CardField.entries.size
    if (list.size < count) return null
    var fields = CardFields(phones = list.drop(count))
    CardField.entries.forEachIndexed { i, field -> fields = fields.with(field, list[i]) }
    return fields
}

// 입력 화면에는 전화번호 칸이 적어도 하나 보이게 한다
private fun CardFields.withPhoneRow() = if (phones.isEmpty()) copy(phones = listOf("")) else this
