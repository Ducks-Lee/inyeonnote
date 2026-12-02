package dev.namecard.app.cards.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.ExportFile
import dev.namecard.app.cards.domain.ExportFormat
import dev.namecard.app.cards.domain.buildExport
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDateTime

// 화면 계층: 명함 목록 화면의 상태

data class CardListState(
    val loading: Boolean = false,
    val cards: List<Card> = emptyList(),
    val error: String? = null,
    val export: ExportState = ExportState(),
    val query: String = "",
) {
    /** 검색어에 맞는 명함. 목록 전체를 받아 폰 안에서 거른다. */
    val visibleCards: List<Card> get() = if (query.isBlank()) cards else cards.filter { it.fields.matches(query) }
}

/** 내보내기를 저장으로 끝낼지, 다른 앱으로 보내기로 끝낼지. */
enum class ExportAction { SAVE, SHARE }

/**
 * 내보내기 진행 상태.
 * ready: 만든 파일. 저장 위치 고르기 화면에서 돌아올 때까지 여기에 둔다(화면이 다시 만들어져도 잃지 않도록).
 * launched: 저장 위치 고르기 화면을 이미 띄웠는지. 화면이 다시 만들어져도 두 번 띄우지 않기 위해서다.
 * message: 결과 안내(몇 장 내보냈는지, 실패 이유).
 */
data class ExportState(
    val preparing: Boolean = false,
    val ready: ExportFile? = null,
    val action: ExportAction = ExportAction.SAVE,
    val launched: Boolean = false,
    val offline: Boolean = false, // 인터넷이 없어 화면이 들고 있던 목록으로 만들었는지
    val message: String? = null,
)

/** 서버에서 목록을 받지 못해 화면이 들고 있던 목록으로 만들었을 때 결과 안내에 덧붙이는 말. */
const val OFFLINE_EXPORT_NOTE = "인터넷이 없어 마지막으로 불러온 목록으로 만들었습니다. 다른 곳에서 고친 내용은 빠졌을 수 있습니다."

/**
 * workDispatcher: 파일 내용 만들기처럼 계산이 많은 일, ioDispatcher: 파일 쓰기. 시험에서는 바꿔 끼운다.
 */
class CardListViewModel(
    private val repository: CardRepository,
    private val workDispatcher: CoroutineDispatcher = Dispatchers.Default,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val _state = MutableStateFlow(CardListState())
    val state: StateFlow<CardListState> = _state

    fun changeQuery(query: String) = _state.update { it.copy(query = query) }

    /** 화면에 들어올 때마다 부른다. 다른 화면에서 등록·수정·삭제한 결과를 반영하기 위해서다. */
    private var refreshJob: Job? = null

    /** 서버에서 목록을 다시 받는다. 화면에 돌아올 때마다 불리므로, 받는 중이면 겹쳐 부르지 않는다. */
    fun refresh() {
        if (refreshJob?.isActive == true) return
        _state.update { it.copy(loading = true, error = null) }
        refreshJob = viewModelScope.launch {
            try {
                val cards = repository.list()
                _state.update { it.copy(loading = false, cards = cards) }
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    /**
     * 내보낼 파일을 만든다. 화면에 보이는 목록이 오래됐을 수 있어 서버에서 목록을 새로 받아 만든다.
     * 서버에 연결하지 못하면(인터넷 없음, 시간 초과) 화면이 들고 있던 목록으로 만들고 그 사실을 알린다.
     * 서버가 응답한 오류(인증 오류, 서버 오류 등)는 대신 만들지 않고 그대로 알린다. 로그인이 풀렸거나
     * 서버에 문제가 있다는 신호라서, 오래된 목록으로 조용히 넘어가면 사용자가 원인을 놓친다.
     */
    fun prepareExport(format: ExportFormat, includeNotes: Boolean, action: ExportAction) {
        // 앞 내보내기가 아직 끝나지 않았으면 덮어쓰지 않는다
        if (_state.value.export.preparing || _state.value.export.ready != null) return
        _state.update { it.copy(export = ExportState(preparing = true, action = action)) }
        exportJob = viewModelScope.launch {
            try {
                var offline = false
                val cards = try {
                    repository.list().also { fresh -> _state.update { it.copy(cards = fresh) } }
                } catch (e: CardError.Network) {
                    offline = true
                    _state.value.cards // 기기 안 저장이 없어서 화면이 들고 있던 목록을 쓴다
                }
                if (cards.isEmpty()) {
                    val message = if (offline) "불러온 명함이 없어 내보낼 수 없습니다. 인터넷 연결을 확인해 주세요." else "내보낼 명함이 없습니다."
                    _state.update { it.copy(export = ExportState(message = message)) }
                    return@launch
                }
                // 명함이 많으면 시간이 걸리므로 화면 스레드 밖에서 만든다
                val file = withContext(workDispatcher) { buildExport(cards, format, includeNotes, LocalDateTime.now()) }
                _state.update { it.copy(export = ExportState(ready = file, action = action, offline = offline)) }
            } catch (e: CardError) {
                _state.update { it.copy(export = ExportState(message = "명함 목록을 받지 못했습니다. 다시 시도해 주세요. (${e.message})")) }
            }
        }
    }

    private var exportJob: Job? = null

    /**
     * 내보내기 화면을 떠날 때 부른다. 만드는 중인 파일과, 만들었지만 아직 저장 화면이나 공유 창을 띄우지 않은 파일을 버린다.
     * 그러지 않으면 다음에 그 화면을 열 때 사용자가 요청하지 않은 저장 화면이 뜬다. 이미 띄운 것은 결과를 기다린다.
     */
    fun abandonExport() {
        val export = _state.value.export
        if (export.launched || (!export.preparing && export.ready == null)) return
        exportJob?.cancel()
        _state.update { it.copy(export = ExportState(message = it.export.message)) }
    }

    /** 저장 위치 고르기 화면을 띄웠다고 표시한다. */
    fun exportLaunched() {
        _state.update { it.copy(export = it.export.copy(launched = true)) }
    }

    /**
     * 파일 쓰기처럼 시간이 걸릴 수 있는 일을 화면 스레드 밖에서 하고, 돌려준 안내를 결과로 알린다.
     * 구글 드라이브처럼 느린 저장 위치에서도 화면이 멈추지 않게 하기 위해서다.
     */
    fun finishExportInBackground(work: () -> String) {
        viewModelScope.launch {
            val message = withContext(ioDispatcher) { work() }
            exportHandled(message)
        }
    }

    /** 화면이 파일을 저장하거나 보낸 뒤 결과를 알린다. 저장을 취소하면 message 없이 부른다. */
    fun exportHandled(message: String?) {
        _state.update {
            val note = if (it.export.offline && message != null) " $OFFLINE_EXPORT_NOTE" else ""
            it.copy(export = ExportState(message = message?.plus(note)))
        }
    }

    fun exportMessageShown() {
        _state.update { it.copy(export = it.export.copy(message = null)) }
    }
}
