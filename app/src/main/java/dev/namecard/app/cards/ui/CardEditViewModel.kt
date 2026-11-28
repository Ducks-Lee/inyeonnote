package dev.namecard.app.cards.ui

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.CardChanges
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.CardScanner
import dev.namecard.app.cards.domain.NoteSource
import dev.namecard.app.cards.domain.ScanImageReader
import dev.namecard.app.cards.domain.appendOtherText
import dev.namecard.app.cards.domain.fillFromScan
import dev.namecard.app.cards.domain.scanRetryable
import dev.namecard.app.cards.domain.NOTE_MAX_LENGTH
import dev.namecard.app.cards.domain.NoteDraft
import dev.namecard.app.cards.domain.PHONES_KEY
import dev.namecard.app.cards.domain.mergeAfterConflict
import dev.namecard.app.cards.domain.noteLength
import dev.namecard.app.cards.domain.RequestKeyMemory
import dev.namecard.app.cards.domain.RequestKeys
import kotlinx.coroutines.CancellationException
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
    /** 새 명함에 붙일 손글씨 메모(촬영 인식으로 읽은 펜 글씨). 사용자가 고칠 수 있다. */
    val handwritingNote: String = "",
    /** 명함 사진을 서버에서 읽는 중. */
    val scanning: Boolean = false,
    /** 촬영 인식 실패 안내(한도 초과, 기능 꺼짐, 읽지 못함 등). */
    val scanError: String? = null,
    /** 같은 사진을 다시 보내 볼 수 있는 실패(연결 끊김 등). */
    val canRetryScan: Boolean = false,
    val loading: Boolean = false,
    val saving: Boolean = false,
    /** 칸별 오류. 키는 항목 이름(예: "email"), 전화번호는 "phones:0" 모양. */
    val fieldErrors: Map<String, String> = emptyMap(),
    val message: String? = null,
    /** 다른 곳에서 먼저 고쳐 저장하지 못한 상태. 다시 불러와야 한다. */
    val changedElsewhere: Boolean = false,
    /**
     * 충돌 뒤 다시 불러왔을 때, 내가 고친 칸인데 다른 곳에서도 다르게 고친 칸.
     * 키는 항목 이름(전화번호는 "phones"), 값은 다른 곳에서 고친 값. 그 칸을 고치면 표시를 지운다.
     */
    val conflicts: Map<String, String> = emptyMap(),
    /** 오류가 아닌 안내(예: 최신 내용을 불러왔고 입력하던 내용은 남겼음). */
    val notice: String? = null,
    /** 저장이 끝난 명함 번호. 화면은 이 값을 보고 앞 화면으로 돌아간다. */
    val savedId: String? = null,
    /** 고칠 명함을 아직 불러오지 못했다. 불러오기 전에는 입력과 저장을 막는다. */
    val loadFailed: Boolean = false,
    /** 고칠 명함이 지워졌다. 화면은 앞 화면으로 돌아간다. */
    val gone: Boolean = false,
    /** 비교 기준 칸. 새 명함은 빈 칸, 고치기는 서버에서 불러온 내용. null이면 아직 불러오지 못했다. */
    val baseline: CardFields? = null,
) {
    /**
     * 저장하지 않고 나가면 사라질 내용이 있는지. 저장한 뒤, 명함이 지워진 뒤에는 묻지 않는다.
     * 처음 불러오는 중에는 기준이 없어 묻지 않고, 충돌 뒤 다시 불러오는 중에는 입력하던 내용을 지키려고 비교한다.
     */
    val hasUnsavedChanges: Boolean get() {
        val base = baseline ?: return false
        if (savedId != null || gone) return false
        return !form.sameContentAs(base) || firstNote.isNotBlank() || handwritingNote.isNotBlank()
    }

    // 저장이 끝났거나(savedId) 명함이 지워졌으면(gone) 화면이 닫히기 전이라도 다시 저장하지 않는다
    val editable: Boolean get() =
        !loading && !saving && !scanning && !changedElsewhere && !loadFailed && savedId == null && !gone
}

fun phoneErrorKey(index: Int) = "phones:$index"

/** 처음 붙일 메모 칸의 오류 키 */
const val FIRST_NOTE_ERROR_KEY = "note"

/** 손글씨 메모 칸의 오류 키 */
const val HANDWRITING_NOTE_ERROR_KEY = "handwritingNote"

class CardEditViewModel(
    private val cardId: String?, // null이면 새 명함
    private val repository: CardRepository,
    // 앱이 정리됐다 다시 떠도 남는 저장소. 새 명함의 입력 내용과 등록 요청 번호를 둔다.
    private val saved: SavedStateHandle = SavedStateHandle(),
    // 촬영 인식(새 명함에서만). 둘 중 하나라도 없으면 촬영 버튼을 보이지 않는다
    private val scanner: CardScanner? = null,
    private val imageReader: ScanImageReader? = null,
    newKey: () -> String = { UUID.randomUUID().toString() },
) : ViewModel() {
    private val requestKeys = RequestKeys(SavedRequestKeyMemory(saved), newKey)

    private val _state = MutableStateFlow(
        if (cardId != null) CardEditState(loading = true)
        else CardEditState(
            form = saved.readFields(FORM) ?: CardFields(phones = listOf("")),
            firstNote = saved[NOTE] ?: "",
            handwritingNote = saved[HANDWRITING] ?: "",
            baseline = CardFields(),
        ),
    )
    val state: StateFlow<CardEditState> = _state

    // 수정할 때 비교 기준이 되는 서버의 내용과 판 번호
    private var original: CardFields? = null
    private var originalVersion: Int? = null
    private var loadJob: Job? = null

    // 마지막으로 보낸 사진. 응답을 못 받았을 때 같은 바이트를 다시 보내면 서버가 이전 결과를 돌려준다(두 번 요금이 나지 않음).
    // 크기(수백 KB)가 저장 상태 한도에 부담이 되어 메모리에만 둔다
    private var lastScanImage: ByteArray? = null

    /** 이 화면에서 촬영 인식을 쓸 수 있는지(새 명함이고 인식 기능이 연결됨). */
    val canScan: Boolean get() = cardId == null && scanner != null && imageReader != null

    init {
        if (cardId != null) load(cardId)
    }

    /**
     * 다시 불러온다. 다른 곳에서 먼저 고친 뒤라면 입력하던 내용을 버리지 않고 최신 내용과 칸마다 합친다
     * (내가 고치지 않은 칸은 최신 값, 내가 고친 칸은 내 값. 양쪽이 다르게 고친 칸은 표시).
     */
    fun reload() {
        val id = cardId ?: return
        val base = original
        // 처음 불러오기에 실패한 경우에는 합칠 입력이 없다
        val mine = if (_state.value.changedElsewhere && base != null) _state.value.form else null
        load(id, base, mine, _state.value.conflicts.keys)
    }

    private fun load(id: String, base: CardFields? = null, mine: CardFields? = null, previousConflicts: Set<String> = emptySet()) {
        if (loadJob?.isActive == true) return // 불러오는 중에 다시 누르면 무시한다
        _state.update { it.copy(loading = true, message = null) }
        loadJob = viewModelScope.launch {
            try {
                val card = repository.get(id)
                original = card.fields
                originalVersion = card.version
                _state.update {
                    if (base != null && mine != null) {
                        val merged = mergeAfterConflict(base, mine, card.fields, previousConflicts)
                        CardEditState(
                            form = merged.fields.withPhoneRow(),
                            baseline = card.fields,
                            conflicts = merged.conflicts,
                            notice = if (merged.conflicts.isEmpty()) {
                                "최신 내용을 불러왔습니다. 입력하던 내용은 그대로 남겼습니다."
                            } else {
                                "최신 내용을 불러왔습니다. 표시된 칸은 다른 곳에서도 고쳤습니다. 확인한 뒤 저장하세요."
                            },
                        )
                    } else {
                        CardEditState(form = card.fields.withPhoneRow(), baseline = card.fields)
                    }
                }
            } catch (e: CardError.NotFound) {
                _state.update { it.copy(loading = false, gone = true, message = e.message) }
            } catch (e: CardError) {
                // 충돌 뒤 다시 불러오기에 실패했으면 충돌 상태를 유지한 채 오류를 보여 준다
                _state.update { it.copy(loading = false, loadFailed = !it.changedElsewhere, message = e.message) }
            }
        }
    }

    fun change(field: CardField, value: String) = edit {
        it.copy(form = it.form.with(field, value), fieldErrors = it.fieldErrors - field.key, conflicts = it.conflicts - field.key)
    }

    fun changePhone(index: Int, value: String) = edit {
        val phones = it.form.phones.toMutableList().also { list -> list[index] = value }
        it.copy(
            form = it.form.copy(phones = phones),
            fieldErrors = it.fieldErrors - phoneErrorKey(index),
            conflicts = it.conflicts.withoutPhonesIfChanged(it.form.phones, phones),
        )
    }

    fun changeFirstNote(value: String) = edit {
        it.copy(firstNote = value, fieldErrors = it.fieldErrors - FIRST_NOTE_ERROR_KEY)
    }

    fun changeHandwritingNote(value: String) = edit {
        it.copy(handwritingNote = value, fieldErrors = it.fieldErrors - HANDWRITING_NOTE_ERROR_KEY)
    }

    /** 고른 사진(주소)을 줄여서 서버로 보내 읽고, 결과를 입력 칸에 채운다. 저장은 사용자가 확인한 뒤 한다. */
    fun scan(imageUri: String) {
        val reader = imageReader ?: return
        if (!canScan || !_state.value.editable) return
        _state.update { it.copy(scanning = true, scanError = null, canRetryScan = false, message = null, notice = null) }
        viewModelScope.launch {
            val image = try {
                reader.read(imageUri)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(scanning = false, scanError = "사진을 읽지 못했습니다. 다른 사진으로 해 주세요") }
                return@launch
            }
            lastScanImage = image
            send(image)
        }
    }

    /** 실패한 사진을 그대로 다시 보낸다. */
    fun retryScan() {
        val image = lastScanImage ?: return
        if (!canScan || !_state.value.editable) return
        _state.update { it.copy(scanning = true, scanError = null, canRetryScan = false) }
        viewModelScope.launch { send(image) }
    }

    private suspend fun send(image: ByteArray) {
        try {
            val result = checkNotNull(scanner).scan(image)
            lastScanImage = null
            edit {
                it.copy(
                    form = fillFromScan(it.form, result.fields).withPhoneRow(),
                    handwritingNote = result.handwriting.ifBlank { it.handwritingNote },
                    firstNote = appendOtherText(it.firstNote, result.other),
                    scanning = false,
                    fieldErrors = emptyMap(),
                    notice = "명함을 읽었습니다. 틀린 곳이 없는지 확인한 뒤 저장하세요.",
                )
            }
        } catch (e: CardError) {
            val retry = scanRetryable(e)
            if (!retry) lastScanImage = null
            _state.update { it.copy(scanning = false, scanError = e.message, canRetryScan = retry) }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // 저장소는 CardError만 던지기로 했지만, 예상하지 못한 오류에도 "읽는 중"에 갇혀 입력이 잠기지 않게 한다
            _state.update {
                it.copy(scanning = false, scanError = "명함을 읽지 못했습니다. 다시 시도하거나 직접 입력해 주세요", canRetryScan = true)
            }
        }
    }

    // 빈 칸을 더하거나 빼는 것만으로는 보낼 전화번호가 바뀌지 않으므로 충돌 표시를 남긴다
    fun addPhone() = edit { it.copy(form = it.form.copy(phones = it.form.phones + "")) }

    fun removePhone(index: Int) = edit {
        val phones = it.form.phones.filterIndexed { i, _ -> i != index }.ifEmpty { listOf("") }
        // 순번이 밀리므로 전화번호 오류 표시는 모두 지운다
        it.copy(
            form = it.form.copy(phones = phones),
            fieldErrors = it.fieldErrors.filterKeys { k -> !k.startsWith("phones") },
            conflicts = it.conflicts.withoutPhonesIfChanged(it.form.phones, phones),
        )
    }

    // 입력을 바꾸고, 새 명함이면 입력 내용을 앱이 정리돼도 남는 곳에 같이 적는다
    private fun edit(change: (CardEditState) -> CardEditState) {
        _state.update(change)
        if (cardId == null) saved.writeDraft(_state.value.form, _state.value.firstNote, _state.value.handwritingNote)
    }

    fun save() {
        val current = _state.value
        if (!current.editable) return
        // 서버와 같은 정리를 먼저 해서, 서버가 알려 주는 전화번호 순번과 화면의 순번을 맞춘다
        val cleaned = current.form.normalized()
        // 서버가 거절할 길이는 보내지 않는다. 화면의 글자 수 표시와 같은 기준이다
        if (cardId == null) {
            val tooLong = buildMap {
                if (noteLength(current.firstNote) > NOTE_MAX_LENGTH) put(FIRST_NOTE_ERROR_KEY, "${NOTE_MAX_LENGTH}자를 넘을 수 없습니다")
                if (noteLength(current.handwritingNote) > NOTE_MAX_LENGTH) {
                    put(HANDWRITING_NOTE_ERROR_KEY, "${NOTE_MAX_LENGTH}자를 넘을 수 없습니다")
                }
            }
            if (tooLong.isNotEmpty()) {
                _state.update { it.copy(fieldErrors = it.fieldErrors + tooLong) }
                return
            }
        }
        val note = current.firstNote.trim()
        val handwriting = current.handwritingNote.trim()
        // 손글씨 메모를 먼저 붙인다. 서버 오류의 "notes[0]"이 어느 칸인지 순서로 알아낸다
        val notes = buildList {
            if (handwriting.isNotEmpty()) add(NoteDraft(handwriting, NoteSource.HANDWRITING))
            if (note.isNotEmpty()) add(NoteDraft(note))
        }
        edit {
            it.copy(
                form = cleaned.withPhoneRow(), firstNote = note, handwritingNote = handwriting, saving = true,
                fieldErrors = emptyMap(), message = null, notice = null, scanError = null, canRetryScan = false,
            )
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
                if (cardId == null) listOf(FORM, NOTE, HANDWRITING, KEY, KEY_TAG).forEach { saved.remove<Any>(it) }
                _state.update { it.copy(saving = false, savedId = savedId) }
            } catch (e: CardError.Invalid) {
                val errors = e.problems.associate { p ->
                    val key = when {
                        p.phoneIndex != null -> phoneErrorKey(p.phoneIndex)
                        p.field.startsWith("notes") -> noteErrorKey(p.field, notes) // "notes[0]"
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
private const val HANDWRITING = "handwritingNote"
private const val KEY = "requestKey"
private const val KEY_TAG = "requestKeyTag"

// 저장 상태는 안드로이드가 프로세스 사이로 넘기는데 크기 한도(약 1MB, 앱 전체 합)가 있다.
// 서버가 받는 최대 입력은 약 3,600자이므로 그보다 넉넉한 8,000자를 넘는 입력은 보관하지 않는다(메모리에만 둔다).
private const val SAVED_FORM_MAX_CHARS = 8_000

/** 요청 번호와 내용 요약값을 SavedStateHandle에 기억한다. 명함 등록과 합치기 화면이 함께 쓴다. */
internal class SavedRequestKeyMemory(private val saved: SavedStateHandle) : RequestKeyMemory {
    override var key: String?
        get() = saved[KEY]
        set(value) { saved[KEY] = value }
    override var contentTag: String?
        get() = saved[KEY_TAG]
        set(value) { saved[KEY_TAG] = value }
}

// SavedStateHandle에는 문자열 목록만 넣는다. 글자 항목(CardField 순서) 뒤에 전화번호를 잇는다. 처음 메모는 따로 둔다.
private fun SavedStateHandle.writeDraft(fields: CardFields, firstNote: String, handwritingNote: String) {
    val list = CardField.entries.map { fields[it] } + fields.phones
    if (list.sumOf { it.length } + firstNote.length + handwritingNote.length > SAVED_FORM_MAX_CHARS) {
        remove<Any>(FORM)
        remove<Any>(NOTE)
        remove<Any>(HANDWRITING)
    } else {
        set(FORM, ArrayList(list))
        set(NOTE, firstNote)
        set(HANDWRITING, handwritingNote)
    }
}

/** 서버 오류의 "notes[0]" 같은 칸 이름을 화면의 메모 칸(손글씨, 일반)으로 바꾼다. */
private fun noteErrorKey(field: String, notes: List<NoteDraft>): String {
    val index = Regex("[0-9]+").find(field)?.value?.toIntOrNull()
    val source = index?.let { notes.getOrNull(it)?.source }
    return if (source == NoteSource.HANDWRITING) HANDWRITING_NOTE_ERROR_KEY else FIRST_NOTE_ERROR_KEY
}

private fun SavedStateHandle.readFields(name: String): CardFields? {
    val list = get<ArrayList<String>>(name) ?: return null
    val count = CardField.entries.size
    if (list.size < count) return null
    var fields = CardFields(phones = list.drop(count))
    CardField.entries.forEachIndexed { i, field -> fields = fields.with(field, list[i]) }
    return fields
}

/** 정리한(빈 칸 제외, 공백 제거) 전화번호 목록이 실제로 바뀌었을 때만 전화번호 충돌 표시를 지운다. */
private fun Map<String, String>.withoutPhonesIfChanged(before: List<String>, after: List<String>): Map<String, String> {
    fun clean(list: List<String>) = list.map { p -> p.trim() }.filter { p -> p.isNotEmpty() }
    return if (clean(before) != clean(after)) this - PHONES_KEY else this
}

// 입력 화면에는 전화번호 칸이 적어도 하나 보이게 한다
private fun CardFields.withPhoneRow() = if (phones.isEmpty()) copy(phones = listOf("")) else this
