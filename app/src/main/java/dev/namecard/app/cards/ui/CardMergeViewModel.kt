package dev.namecard.app.cards.ui

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardField
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.MergeDraft
import dev.namecard.app.cards.domain.MergeRequest
import dev.namecard.app.cards.domain.MergeSide
import dev.namecard.app.cards.domain.RequestKeys
import dev.namecard.app.cards.domain.chainedMergeWarning
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.UUID

// 화면 계층: 두 명함 비교·합치기 화면의 상태. 칸 선택 규칙은 도메인(MergeDraft)에 있다.

data class CardMergeState(
    val loading: Boolean = true,
    val draft: MergeDraft? = null,
    /** 이어서 합치기 경고(지워질 명함에 아직 되돌릴 수 있는 합치기가 있음). */
    val warning: String? = null,
    /**
     * 이어서 합치기 경고를 확인했는지(확인에 실패한 경우도 끝난 것으로 친다). 확인이 끝나기 전에는 합치기를 막는다.
     * 경고를 보기 전에 합쳐 이전 합치기를 되돌릴 수 없게 되는 일을 막기 위해서다.
     */
    val warningChecked: Boolean = false,
    val submitting: Boolean = false,
    /**
     * 보낸 합치기의 결과를 아직 모른다(연결 실패). 서버가 이미 처리했을 수 있으므로 결과를 확인할 때까지
     * 선택을 바꾸지 못하고, 같은 내용과 같은 요청 고유 번호로 다시 보내기만 할 수 있다.
     */
    val awaitingResult: Boolean = false,
    val message: String? = null,
    /** 다른 곳에서 두 명함 중 하나를 먼저 고쳤다. 최신 내용으로 다시 비교해야 한다. */
    val changedElsewhere: Boolean = false,
    /** 한쪽 명함이 이미 없어 합칠 수 없다. 안내를 보여 준 뒤 명함 목록으로 돌아간다. */
    val goneMessage: String? = null,
    /** 합친 명함 번호. 정해지면 그 명함의 상세 화면으로 간다. */
    val mergedCardId: String? = null,
) {
    /** 선택을 바꿀 수 있는지. */
    val editable: Boolean get() = !submitting && !changedElsewhere && !awaitingResult

    /** 합치기(또는 다시 보내기) 버튼을 누를 수 있는지. */
    val canSubmit: Boolean
        get() = !submitting && !changedElsewhere &&
            (awaitingResult || (warningChecked && draft?.canSubmit == true))
}

class CardMergeViewModel(
    private val firstId: String,
    private val secondId: String,
    private val repository: CardRepository,
    private val saved: SavedStateHandle = SavedStateHandle(),
    newKey: () -> String = { UUID.randomUUID().toString() },
) : ViewModel() {
    // 합치기 요청 번호. 응답을 못 받아 다시 보내면 같은 번호로 보내 서버가 한 번만 처리하게 한다.
    // 앱이 정리됐다 다시 떠도 남게 SavedStateHandle에 둔다.
    private val keys = RequestKeys(SavedRequestKeyMemory(saved), newKey)

    // 결과를 모르는 보낸 요청. 번호와 함께 SavedStateHandle에 남겨, 다시 뜬 화면이 같은 요청을 다시 보내 처음 결과를 받게 한다.
    // 서버가 합치기를 끝낸 뒤 응답을 받기 전에 앱이 정리되면, 다시 떴을 때 명함을 불러오면 한 장이 이미 없어
    // "합칠 수 없음"으로 보이기 때문이다.
    private var pending: MergeRequest?
        get() = saved.get<ArrayList<String>>(PENDING)?.let { MergeRequest.fromParts(it) }
        set(value) {
            if (value == null) saved.remove<ArrayList<String>>(PENDING) else saved[PENDING] = ArrayList(value.toParts())
        }

    private val _state = MutableStateFlow(CardMergeState())
    val state: StateFlow<CardMergeState> = _state

    init {
        val request = pending
        if (request != null) {
            // 명함을 불러오기 전에 같은 요청을 다시 보내 결과부터 확인한다
            _state.update { it.copy(awaitingResult = true) }
            send(request, reloadAfterRejection = true)
        } else {
            load()
        }
    }

    /** 두 명함을 불러온다. 이미 비교하던 중이면(다시 비교) 고른 칸은 그대로 둔다. */
    fun load() = load(restore = null)

    // restore: 다시 뜬 화면에서 서버가 거절한 요청. 그 요청의 칸 선택과 고른 전화번호를 최신 명함 위에 다시 채운다
    private fun load(restore: MergeRequest?) {
        _state.update { it.copy(loading = true, message = null, warningChecked = false) }
        viewModelScope.launch {
            try {
                val (first, second) = coroutineScope {
                    val a = async { repository.get(firstId) }
                    val b = async { repository.get(secondId) }
                    a.await() to b.await()
                }
                var draft = _state.value.draft?.refreshed(first, second) ?: MergeDraft.start(first, second)
                if (restore != null) draft = draft.restoredFrom(restore)
                _state.update { it.copy(loading = false, draft = draft, changedElsewhere = false) }
                loadWarning(draft)
            } catch (e: CardError.NotFound) {
                _state.update { it.copy(loading = false, goneMessage = GONE) }
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, message = e.message) }
            }
        }
    }

    private suspend fun loadWarning(draft: MergeDraft) {
        val newer = draft.card(draft.newerSide)
        val warning = try {
            chainedMergeWarning(repository.undoableMerges(newer.id))
        } catch (e: CardError) {
            "지워질 명함에 되돌릴 수 있는 합치기가 있는지 확인하지 못했습니다. 있다면 이번에 합치면 그 합치기는 되돌릴 수 없게 됩니다."
        }
        _state.update { it.copy(warning = warning, warningChecked = true) }
    }

    fun choose(field: CardField, side: MergeSide) = updateDraft { it.choose(field, side) }

    fun togglePhone(phone: String) = updateDraft { it.togglePhone(phone) }

    private fun updateDraft(change: (MergeDraft) -> MergeDraft) {
        if (!_state.value.editable) return
        _state.update { s -> s.copy(draft = s.draft?.let(change), message = null) }
    }

    /** 합치기. 앞서 보낸 요청의 결과를 모르면(연결 실패) 그 요청을 같은 내용으로 다시 보낸다. */
    fun merge() {
        val s = _state.value
        if (!s.canSubmit) return
        val request = pending ?: s.draft?.toRequest() ?: return
        pending = request
        send(request, reloadAfterRejection = false)
    }

    /**
     * 요청을 보낸다. 보낼 내용이 같으면 같은 번호, 바뀌면 새 번호다(서버는 같은 번호로 다른 내용이 오면 거절한다).
     * reloadAfterRejection: 다시 뜬 화면에서 결과를 확인하던 중이면, 서버가 거절했을 때 명함을 불러와 비교 화면을 보여 준다.
     */
    private fun send(request: MergeRequest, reloadAfterRejection: Boolean) {
        val key = keys.forAction(listOf("merge") + request.toParts())
        _state.update { it.copy(submitting = true, message = null) }
        viewModelScope.launch {
            try {
                val result = repository.merge(request, key)
                finish()
                _state.update { it.copy(submitting = false, awaitingResult = false, mergedCardId = result.card.id) }
                return@launch
            } catch (e: CardError.Network) {
                // 서버가 처리했을 수 있다. 요청과 번호를 그대로 두고, 같은 내용으로 다시 보내기만 허용한다
                _state.update {
                    it.copy(
                        submitting = false,
                        awaitingResult = true,
                        message = "서버에 연결하지 못해 합쳐졌는지 모릅니다. \"다시 보내기\"를 누르면 같은 내용으로 다시 보냅니다. 결과를 확인하기 전에는 선택을 바꿀 수 없습니다.",
                    )
                }
                return@launch
            } catch (e: CardError.ChangedElsewhere) {
                finish()
                _state.update { it.copy(submitting = false, awaitingResult = false, changedElsewhere = true, message = CHANGED) }
            } catch (e: CardError.NotFound) {
                finish()
                _state.update { it.copy(submitting = false, awaitingResult = false, goneMessage = GONE) }
                return@launch
            } catch (e: CardError.Invalid) {
                finish()
                _state.update { it.copy(submitting = false, awaitingResult = false, message = e.problems.firstOrNull()?.message ?: e.message) }
            } catch (e: CardError.Server) {
                finish()
                if (e.status == 410) {
                    _state.update { it.copy(submitting = false, awaitingResult = false, goneMessage = "이 합치기로 만든 명함이 이미 지워졌습니다.") }
                    return@launch
                }
                _state.update { it.copy(submitting = false, awaitingResult = false, message = e.message) }
            } catch (e: CardError) {
                finish()
                _state.update { it.copy(submitting = false, awaitingResult = false, message = e.message) }
            }
            // 서버가 거절했다(합쳐지지 않음). 다시 뜬 화면이라 아직 명함을 불러오지 않았으면 불러와 비교 화면을 보여 준다
            if (reloadAfterRejection && _state.value.draft == null) reloadKeepingMessage(request)
        }
    }

    // 거절 이유(예: 다른 곳에서 먼저 고침)를 남긴 채 명함을 불러온다
    private fun reloadKeepingMessage(request: MergeRequest) {
        val message = _state.value.message
        load(restore = request)
        _state.update { it.copy(message = message) }
    }

    // 결과가 정해졌다(성공이든 거절이든). 보낸 요청과 번호를 잊는다
    private fun finish() {
        pending = null
        keys.clear()
    }

    private companion object {
        const val PENDING = "pendingMerge"
        const val GONE = "두 명함 중 하나가 이미 지워졌거나 다른 명함과 합쳐졌습니다."
        const val CHANGED = "다른 곳에서 두 명함 중 하나를 먼저 고쳤습니다. 최신 내용으로 다시 비교해 주세요."
    }
}
