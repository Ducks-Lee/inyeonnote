package dev.namecard.app.notices.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.notices.domain.NoticeChannel
import dev.namecard.app.notices.domain.NoticeSession
import dev.namecard.app.notices.domain.checkNotice
import dev.namecard.app.notices.domain.noticeRecipientOf
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

// 화면 계층: 공지 화면의 상태. 받을 사람 고르기 → 글 쓰기 → 보내기(문자는 한 명씩, 카카오톡은 공유 화면) 순서다.

enum class NoticeStep { PICK, WRITE, SEND }

data class NoticeState(
    val loading: Boolean = false,
    val error: String? = null,
    val cards: List<Card> = emptyList(),
    val query: String = "",
    /** 고른 명함 번호. 고른 순서대로 보낸다. */
    val selected: List<String> = emptyList(),
    val step: NoticeStep = NoticeStep.PICK,
    val text: String = "",
    val channel: NoticeChannel = NoticeChannel.SMS,
    /** 다음 단계로 못 넘어간 이유. */
    val problem: String? = null,
    val session: NoticeSession? = null,
    /** 한 번 보여 줄 안내(예: 문자 앱을 열지 못함). */
    val message: String? = null,
) {
    /** 검색어에 맞는 명함. 명함 목록과 같은 검색 규칙을 쓴다. */
    val visibleCards: List<Card> get() = if (query.isBlank()) cards else cards.filter { it.fields.matches(query) }

    val selectedCards: List<Card> get() = selected.mapNotNull { id -> cards.firstOrNull { it.id == id } }

    /** 보내기 단계에서 뒤로 가면 보낸 사람 체크가 사라지는지. 그렇다면 먼저 묻는다. */
    val hasProgress: Boolean get() = session?.let { it.opened.isNotEmpty() || it.sent.isNotEmpty() || it.kakaoOpened } == true
}

class NoticeViewModel(private val repository: CardRepository) : ViewModel() {
    private val _state = MutableStateFlow(NoticeState())
    val state: StateFlow<NoticeState> = _state

    init {
        refresh()
    }

    fun refresh() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val cards = repository.list()
                // 그사이 지워진 명함은 고른 목록에서도 뺀다
                _state.update { s -> s.copy(loading = false, cards = cards, selected = s.selected.filter { id -> cards.any { it.id == id } }) }
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    fun changeQuery(query: String) = _state.update { it.copy(query = query) }

    fun toggle(cardId: String) = _state.update { s ->
        val selected = if (cardId in s.selected) s.selected - cardId else s.selected + cardId
        s.copy(selected = selected, problem = null)
    }

    /** 받을 사람을 다 골랐다. */
    fun toWrite() = _state.update { s ->
        if (s.selected.isEmpty()) s.copy(problem = "받을 사람을 한 명 이상 골라 주세요") else s.copy(step = NoticeStep.WRITE, problem = null)
    }

    fun changeText(text: String) = _state.update { it.copy(text = text, problem = null) }

    fun chooseChannel(channel: NoticeChannel) = _state.update { it.copy(channel = channel, problem = null) }

    /** 글을 다 썼다. 확인을 통과하면 보내기 단계로 간다. */
    fun start() = _state.update { s ->
        val recipients = s.selectedCards.map(::noticeRecipientOf)
        val problem = checkNotice(s.text, recipients, s.channel)
        if (problem != null) {
            s.copy(problem = problem)
        } else {
            s.copy(step = NoticeStep.SEND, problem = null, session = NoticeSession(s.channel, s.text.trim(), recipients))
        }
    }

    /** 한 단계 앞으로. 보내기 단계에서 돌아가면 진행 상황(보낸 사람 체크)을 버린다. */
    fun back() = _state.update { s ->
        when (s.step) {
            NoticeStep.PICK -> s
            NoticeStep.WRITE -> s.copy(step = NoticeStep.PICK, problem = null)
            NoticeStep.SEND -> s.copy(step = NoticeStep.WRITE, session = null, problem = null)
        }
    }

    // --- 보내기 ---

    fun smsOpened(cardId: String) = updateSession { it.smsOpened(cardId) }

    /** 문자 앱이나 카카오톡에서 돌아왔다. */
    fun returned() = updateSession { it.returnedFromSms() }

    fun smsOpenFailed(cardId: String) {
        updateSession { it.smsOpenFailed(cardId) }
        _state.update { it.copy(message = "문자 앱을 열지 못했습니다. 문자 앱이 있는지 확인해 주세요.") }
    }

    fun answer(wasSent: Boolean) = updateSession { it.answer(wasSent) }

    fun toggleSent(cardId: String) = updateSession { it.toggleSent(cardId) }

    fun kakaoOpened() = updateSession { it.kakaoShareOpened() }

    fun kakaoMissing() = _state.update { it.copy(message = "카카오톡이 없어 다른 앱을 고르는 화면을 열었습니다.") }

    fun shareFailed() = _state.update { it.copy(message = "글을 보낼 앱을 열지 못했습니다.") }

    fun messageShown() = _state.update { it.copy(message = null) }

    private fun updateSession(change: (NoticeSession) -> NoticeSession) =
        _state.update { s -> s.session?.let { s.copy(session = change(it)) } ?: s }
}
