package dev.namecard.app.exchange.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.exchange.domain.CardContent
import dev.namecard.app.exchange.domain.CardField
import dev.namecard.app.exchange.domain.CardPreview
import dev.namecard.app.exchange.domain.ExchangeChannel
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.exchange.domain.ExchangeRepository
import dev.namecard.app.exchange.domain.IncomingRequest
import dev.namecard.app.exchange.domain.MyCard
import dev.namecard.app.exchange.domain.WebCardLink
import dev.namecard.app.exchange.domain.checkMyCard
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

// 화면 계층(상태): 내 전자명함 편집과 QR, 웹 명함 미리보기와 교환 요청, 받은 교환 요청, 명함 목록의 "받은 교환 요청 N건".

/** 입력 칸의 전화번호 글(쉼표나 줄바꿈으로 나눔)을 목록으로. */
fun phonesOf(text: String): List<String> = text.split(',', '\n').map { it.trim() }.filter { it.isNotEmpty() }

data class MyCardState(
    val loading: Boolean = true,
    // 서버에서 내 명함을 읽었거나 "아직 없음"을 확인함. 그 전에는 저장하지 않는다(빈 내용으로 덮어쓰지 않게)
    val loaded: Boolean = false,
    val form: CardContent = CardContent(),
    val phonesText: String = "",
    val publicFields: Set<CardField> = CardField.defaultPublic,
    val photoPublic: Boolean = true, // 사진은 기본 공개(올리는 것 자체가 보이려는 선택). 화면의 스위치 값
    val savedPhotoPublic: Boolean = true, // 서버에 저장된 사진 공개 여부
    val photoId: String? = null, // 서버에 있는 사진 번호. 없으면 null
    val photo: ByteArray? = null, // 화면에 그릴 내 사진(JPEG)
    val photoBusy: Boolean = false,
    val version: Int? = null, // null이면 아직 저장한 적 없음
    val webLink: String? = null,
    val saving: Boolean = false,
    val dirty: Boolean = false,
    val error: String? = null,
    val message: String? = null,
) {
    val content: CardContent get() = form.copy(phones = phonesOf(phonesText))

    val canSave: Boolean get() = loaded && !saving && !loading

    /** 사진 공개 스위치를 바꾸고 아직 저장하지 않음. 이때 사진을 올리면 저장된 이전 설정(예: 공개)으로 보이므로 막는다. */
    val photoChoiceUnsaved: Boolean get() = photoPublic != savedPhotoPublic

    /** 사진은 내 전자명함을 한 번 저장한 뒤에 올릴 수 있다(서버가 전자명함에 붙여 저장한다). */
    val canChangePhoto: Boolean get() = canSave && version != null && !photoBusy && !photoChoiceUnsaved
}

class MyCardViewModel(private val repo: ExchangeRepository, private val apiBase: String) : ViewModel() {
    private val _state = MutableStateFlow(MyCardState())
    val state: StateFlow<MyCardState> = _state

    fun load() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val card = repo.myCard()
                _state.update {
                    val base = if (card == null) it else it.applied(card)
                    base.copy(loading = false, loaded = true)
                }
                refreshPhotoIfNeeded()
            } catch (e: ExchangeError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    /** 서버가 돌려준 내 명함 전체(내용, 공개 칸, 판 번호, 링크)를 화면 상태에 반영한다. */
    private fun MyCardState.applied(card: MyCard) = copy(
        form = card.content,
        phonesText = card.content.phones.joinToString(", "),
        publicFields = card.publicFields,
        photoPublic = card.photoPublic,
        savedPhotoPublic = card.photoPublic,
        photoId = card.photoId,
        photo = if (card.photoId == photoId) photo else null, // 다른 폰에서 사진을 바꿨으면 새로 받는다
        version = card.version,
        webLink = WebCardLink.build(apiBase, card.linkToken),
        dirty = false,
    )

    // 저장하는 동안에는 고치지 않는다(저장 결과가 그사이 고친 내용을 덮어쓰지 않게)
    fun edit(change: (CardContent) -> CardContent) =
        _state.update { if (it.saving) it else it.copy(form = change(it.form), dirty = true) }

    fun editPhones(text: String) = _state.update { if (it.saving) it else it.copy(phonesText = text, dirty = true) }

    fun togglePhotoPublic(on: Boolean) = _state.update { if (it.saving) it else it.copy(photoPublic = on, dirty = true) }

    /** 서버에 사진이 있는데 화면에 아직 없으면 받아 온다. 받지 못해도 다른 기능은 막지 않는다. */
    private suspend fun refreshPhotoIfNeeded() {
        val s = _state.value
        val wanted = s.photoId ?: return
        if (s.photo != null) return
        val photo = try {
            repo.myPhoto()
        } catch (e: ExchangeError) {
            return
        }
        // 받는 사이 사진을 새로 올리거나 지웠으면 늦게 온 이전 사진으로 덮어쓰지 않는다
        _state.update { if (it.photoId == wanted && it.photo == null) it.copy(photo = photo) else it }
    }

    /**
     * 사진 올리기·바꾸기. prepare: 고른 그림을 정사각형 JPEG로 만드는 일(화면이 넘겨 준다).
     * 글 칸의 저장하지 않은 수정은 그대로 둔다(사진은 칸과 따로 저장된다).
     */
    fun uploadPhoto(prepare: suspend () -> ByteArray) {
        if (!_state.value.canChangePhoto) return
        _state.update { it.copy(photoBusy = true, error = null) }
        viewModelScope.launch {
            try {
                val jpeg = prepare()
                val saved = repo.uploadPhoto(jpeg)
                _state.update {
                    val message = if (it.photoId == null) "사진을 붙였습니다" else "사진을 바꿨습니다"
                    it.copy(photoBusy = false, photoId = saved.photoId, photo = jpeg, message = message)
                }
            } catch (e: ExchangeError) {
                _state.update { it.copy(photoBusy = false, error = e.message) }
            }
        }
    }

    fun deletePhoto() {
        if (!_state.value.canChangePhoto || _state.value.photoId == null) return
        _state.update { it.copy(photoBusy = true, error = null) }
        viewModelScope.launch {
            try {
                repo.deletePhoto()
                _state.update { it.copy(photoBusy = false, photoId = null, photo = null, message = "사진을 지웠습니다") }
            } catch (e: ExchangeError) {
                _state.update { it.copy(photoBusy = false, error = e.message) }
            }
        }
    }

    fun togglePublic(field: CardField, on: Boolean) = _state.update {
        if (it.saving) it else it.copy(publicFields = if (on) it.publicFields + field else it.publicFields - field, dirty = true)
    }

    fun save() {
        val s = _state.value
        if (!s.canSave) return
        checkMyCard(s.content, s.publicFields)?.let { msg -> _state.update { it.copy(error = msg) }; return }
        _state.update { it.copy(saving = true, error = null) }
        viewModelScope.launch {
            try {
                val saved = repo.saveMyCard(s.content, s.publicFields, s.version, s.photoPublic)
                _state.update { it.applied(saved).copy(saving = false, message = "저장했습니다") }
                refreshPhotoIfNeeded()
            } catch (e: ExchangeError) {
                val msg = if (e is ExchangeError.Conflict) "${e.message} [다시 불러오기]를 눌러 주세요" else e.message
                _state.update { it.copy(saving = false, error = msg) }
            }
        }
    }

    /** 링크 새로 만들기. 저장하지 않은 수정이 있으면 하지 않는다(서버의 최신 내용으로 화면을 바꾸기 때문). */
    fun renewLink() {
        if (_state.value.dirty || !_state.value.canSave) return
        _state.update { it.copy(saving = true, error = null) }
        viewModelScope.launch {
            try {
                val saved = repo.renewLink()
                // 다른 폰에서 먼저 고친 내용이 있을 수 있으니 판 번호만이 아니라 서버의 최신 내용 전체를 반영한다
                _state.update {
                    it.applied(saved).copy(saving = false, message = "새 링크를 만들었습니다. 이전 링크와 QR은 더 열리지 않습니다")
                }
                refreshPhotoIfNeeded()
            } catch (e: ExchangeError) {
                _state.update { it.copy(saving = false, error = e.message) }
            }
        }
    }

    fun messageShown() = _state.update { it.copy(message = null) }
}

data class PreviewState(
    val loading: Boolean = true,
    val preview: CardPreview? = null,
    val photo: ByteArray? = null, // 상대가 공개한 사진
    val sending: Boolean = false,
    val sent: Boolean = false,
    val exchangedCardId: String? = null, // 교환을 마쳐 내 명함 목록에 생긴 상대 명함(서로 요청이면 바로, NFC는 상대가 누른 뒤)
    val waitingPeer: Boolean = false, // NFC로 맞댄 뒤 내가 먼저 눌렀다. 상대도 누르면 교환이 끝나는지 지켜보는 중
    val needMyCard: Boolean = false,
    val error: String? = null,
)

class PreviewViewModel(
    private val repo: ExchangeRepository,
    private val token: String,
    private val channel: ExchangeChannel,
    private val pollEveryMs: Long = PEER_POLL_MS,
) : ViewModel() {
    private val _state = MutableStateFlow(PreviewState())
    val state: StateFlow<PreviewState> = _state

    fun load() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val preview = repo.preview(token)
                _state.update { it.copy(loading = false, preview = preview) }
                if (preview.hasPhoto) {
                    val photo = try {
                        repo.previewPhoto(token)
                    } catch (e: ExchangeError) {
                        null // 사진을 못 받아도 명함과 [교환 요청]은 그대로 보인다
                    }
                    _state.update { it.copy(photo = photo) }
                }
            } catch (e: ExchangeError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    fun request() {
        _state.update { it.copy(sending = true, error = null, needMyCard = false) }
        viewModelScope.launch {
            try {
                val sent = repo.requestExchange(token, channel)
                val waiting = sent.cardId == null && channel == ExchangeChannel.NFC
                _state.update { it.copy(sending = false, sent = true, exchangedCardId = sent.cardId, waitingPeer = waiting) }
                if (waiting) watchPeer(sent.requestId)
            } catch (e: ExchangeError.MyCardRequired) {
                _state.update { it.copy(sending = false, needMyCard = true, error = e.message) }
            } catch (e: ExchangeError) {
                _state.update { it.copy(sending = false, error = e.message) }
            }
        }
    }

    /**
     * NFC로 맞댄 두 사람은 보통 함께 화면을 보고 각자 누른다. 내가 먼저 눌렀으면 상대가 누르는 순간 서버에서 교환이 끝나므로,
     * 이 화면이 열려 있는 동안 잠깐씩 확인해 끝났다고 알린다. 정해진 횟수가 지나면 멈춘다(상대의 받은 교환 요청에는 남아 있다).
     */
    private suspend fun watchPeer(requestId: String) {
        repeat(PEER_POLL_TIMES) {
            delay(pollEveryMs)
            val cardId = try {
                repo.sentCardId(requestId)
            } catch (e: ExchangeError) {
                null // 잠깐 연결이 끊겨도 다음 확인 때 다시 본다
            }
            if (cardId != null) {
                _state.update { it.copy(exchangedCardId = cardId, waitingPeer = false) }
                return
            }
        }
        _state.update { it.copy(waitingPeer = false) }
    }

    private companion object {
        const val PEER_POLL_MS = 2_000L
        const val PEER_POLL_TIMES = 60 // 2분
    }
}

data class IncomingState(
    val loading: Boolean = true,
    val requests: List<IncomingRequest> = emptyList(),
    val photos: Map<String, ByteArray> = emptyMap(), // 요청 번호별 요청한 사람 사진(공개한 경우만)
    val busyId: String? = null,
    val error: String? = null,
    val message: String? = null,
    val savedCardId: String? = null, // 방금 승인해 내 명함 목록에 생긴 명함
)

class IncomingViewModel(private val repo: ExchangeRepository) : ViewModel() {
    private val _state = MutableStateFlow(IncomingState())
    val state: StateFlow<IncomingState> = _state

    fun load() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val list = repo.incoming()
                // 사진은 요청한 사람의 지금 공개 상태를 따른다. 다시 불러올 때마다 새로 받는다(비공개로 바꾼 사진이 남지 않게)
                _state.update { it.copy(loading = false, requests = list, photos = emptyMap()) }
                for (r in list.filter { it.hasPhoto }) {
                    val photo = try {
                        repo.requesterPhoto(r.id)
                    } catch (e: ExchangeError) {
                        null
                    } ?: continue
                    _state.update { it.copy(photos = it.photos + (r.id to photo)) }
                }
            } catch (e: ExchangeError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    fun approve(id: String) = decide(id) {
        // 화면에서 본 요청의 기한을 함께 보낸다. 그사이 상대가 다시 요청해 내용이 바뀌었으면 서버가 409로 알린다
        val seen = _state.value.requests.firstOrNull { it.id == id }?.expiresAt
        val cardId = repo.approve(id, seen)
        _state.update { it.copy(message = "명함 목록에 저장했습니다. 상대 명함 목록에도 내 명함이 들어갑니다", savedCardId = cardId) }
    }

    fun reject(id: String) = decide(id) {
        repo.reject(id)
        _state.update { it.copy(message = "거절했습니다") }
    }

    private fun decide(id: String, action: suspend () -> Unit) {
        if (_state.value.busyId != null) return
        _state.update { it.copy(busyId = id, error = null) }
        viewModelScope.launch {
            try {
                action()
                _state.update { s -> s.copy(busyId = null, requests = s.requests.filterNot { it.id == id }) }
            } catch (e: ExchangeError) {
                // 이미 처리됐거나 기한이 지난 요청이면 목록에서 뺀다
                if (e is ExchangeError.Conflict && e.code == "exchange_changed") {
                    _state.update { it.copy(busyId = null, error = e.message) }
                    load()
                    return@launch
                }
                val gone = e is ExchangeError.NotFound || e is ExchangeError.Conflict
                _state.update { s ->
                    s.copy(busyId = null, error = e.message, requests = if (gone) s.requests.filterNot { it.id == id } else s.requests)
                }
            }
        }
    }

    fun messageShown() = _state.update { it.copy(message = null) }
}

/** 명함 목록 위 "받은 교환 요청 N건". 실패하면 조용히 0건으로 둔다(목록 화면을 막지 않게). */
class ExchangeBadgeViewModel(private val repo: ExchangeRepository) : ViewModel() {
    private val _count = MutableStateFlow(0)
    val count: StateFlow<Int> = _count

    fun refresh() {
        viewModelScope.launch {
            _count.value = try {
                repo.incoming().size
            } catch (e: ExchangeError) {
                _count.value
            }
        }
    }
}
