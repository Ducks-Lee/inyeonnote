package dev.namecard.app.exchange.ui

import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardScanner
import dev.namecard.app.cards.domain.ScanImageReader
import dev.namecard.app.cards.domain.ScannedCard
import dev.namecard.app.exchange.domain.CardContent
import kotlinx.coroutines.CompletableDeferred
import dev.namecard.app.exchange.domain.CardField
import dev.namecard.app.exchange.domain.CardPreview
import dev.namecard.app.exchange.domain.ExchangeChannel
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.exchange.domain.ExchangeRepository
import dev.namecard.app.exchange.domain.IncomingRequest
import dev.namecard.app.exchange.domain.MyCard
import dev.namecard.app.exchange.domain.SentExchange
import dev.namecard.app.exchange.domain.onlyPublic
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

private const val TOKEN_A = "AbCdEfGhIjKlMnOpQrStUvWxYz012345_-xy"
private const val TOKEN_B = "ZyXwVuTsRqPoNmLkJiHgFeDcBa987654_-ab"

/** 서버 흉내. 다른 폰에서 고친 내용(serverCard)을 바꿔 둘 수 있다. */
private class FakeRepo : ExchangeRepository {
    var failLoad = false
    var serverCard: MyCard? = null
    var saves = 0

    override suspend fun myCard(): MyCard? = if (failLoad) throw ExchangeError.Server(500, "오류") else serverCard

    var lastPhotoPublic: Boolean? = null
    var photo: ByteArray? = null
    var failPhoto = false
    var previewHasPhoto = false

    override suspend fun saveMyCard(
        content: CardContent,
        publicFields: Set<CardField>,
        expectedVersion: Int?,
        photoPublic: Boolean,
    ): MyCard {
        saves++
        lastPhotoPublic = photoPublic
        val saved = MyCard(
            content, publicFields, content.onlyPublic(publicFields), TOKEN_A, (serverCard?.version ?: 0) + 1,
            serverCard?.photoId, photoPublic,
        )
        serverCard = saved
        return saved
    }

    override suspend fun myPhoto(): ByteArray? = photo

    override suspend fun uploadPhoto(jpeg: ByteArray): MyCard {
        if (failPhoto) throw ExchangeError.Invalid("JPEG, PNG, WebP 사진만 올릴 수 있습니다")
        photo = jpeg
        return serverCard!!.copy(photoId = "p${jpeg.size}").also { serverCard = it }
    }

    override suspend fun deletePhoto(): MyCard {
        photo = null
        return serverCard!!.copy(photoId = null).also { serverCard = it }
    }

    override suspend fun previewPhoto(token: String): ByteArray? = photo

    override suspend fun requesterPhoto(requestId: String): ByteArray? = if (requestId == "r1") photo else null

    override suspend fun renewLink(): MyCard = serverCard!!.copy(linkToken = TOKEN_B, version = serverCard!!.version + 1)
        .also { serverCard = it }

    override suspend fun preview(token: String): CardPreview = CardPreview(CardContent(name = "상대"), false, previewHasPhoto)

    var exchangedCardId: String? = null

    override suspend fun requestExchange(token: String, channel: ExchangeChannel): SentExchange = SentExchange("r1", exchangedCardId)

    // 보낸 요청 r1이 교환을 마쳤는지 확인한 횟수와, 몇 번째 확인부터 끝났다고 답할지(0이면 끝나지 않음)
    var sentChecks = 0
    var doneAtCheck = 0

    override suspend fun sentCardId(requestId: String): String? {
        sentChecks++
        return if (requestId == "r1" && doneAtCheck in 1..sentChecks) "c9" else null
    }

    var incomingList: List<IncomingRequest> = emptyList()

    override suspend fun incoming(): List<IncomingRequest> = incomingList

    override suspend fun approve(requestId: String, seenExpiresAt: String?): String = "c1"

    override suspend fun reject(requestId: String) = Unit
}

@OptIn(ExperimentalCoroutinesApi::class)
class MyCardViewModelTest {
    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private val base = "https://api.example.com"

    @Test
    fun failed_load_does_not_allow_saving_over_server_card() {
        val repo = FakeRepo().apply { failLoad = true }
        val vm = MyCardViewModel(repo, base)
        vm.load()
        assertFalse(vm.state.value.canSave)
        vm.edit { it.copy(name = "빈 화면에서 쓴 이름") }
        vm.save()
        assertEquals(0, repo.saves)
    }

    @Test
    fun new_card_can_be_saved_after_server_says_none() {
        val repo = FakeRepo()
        val vm = MyCardViewModel(repo, base)
        vm.load()
        assertTrue(vm.state.value.canSave)
        vm.edit { it.copy(name = "김교환") }
        vm.save()
        assertEquals(1, repo.saves)
        assertEquals("$base/c/$TOKEN_A", vm.state.value.webLink)
    }

    /** 명함 모듈의 인식 흉내. gate를 두면 결과를 그 순간까지 붙잡아 둔다. */
    private class FakeScanner(var fields: CardFields) : CardScanner {
        var sent = 0
        var error: CardError? = null
        var gate: CompletableDeferred<Unit>? = null
        override suspend fun scan(jpeg: ByteArray): ScannedCard {
            sent++
            gate?.await()
            error?.let { error = null; throw it }
            return ScannedCard("s1", fields, handwriting = "손글씨", other = "기타", reused = false)
        }
    }

    private val reader = object : ScanImageReader {
        override suspend fun read(uri: String): ByteArray = uri.toByteArray()
    }

    @Test
    fun scan_fills_fields_without_saving() {
        val repo = FakeRepo()
        val scanner = FakeScanner(CardFields(name = "김민수", company = "한빛물산", phones = listOf("010-0345-6789")))
        val vm = MyCardViewModel(repo, base, scanner, reader)
        vm.load()
        vm.editPhones("02-111-2222")
        vm.edit { it.copy(career = "영업 10년") }
        vm.scan("content://photo/1")
        val s = vm.state.value
        assertEquals("김민수", s.form.name)
        assertEquals("한빛물산", s.form.company)
        assertEquals("010-0345-6789", s.phonesText)
        assertEquals("영업 10년", s.form.career)
        assertTrue(s.dirty)
        assertFalse(s.scanning)
        assertEquals(0, repo.saves)
        vm.save()
        assertEquals(1, repo.saves)
        assertEquals("김민수", repo.serverCard!!.content.name)
    }

    @Test
    fun result_without_phones_keeps_typed_phone_text() {
        val vm = MyCardViewModel(FakeRepo(), base, FakeScanner(CardFields(name = "김민수")), reader)
        vm.load()
        vm.editPhones("02-111-2222\n010-3333-4444")
        vm.scan("content://photo/1")
        assertEquals("02-111-2222\n010-3333-4444", vm.state.value.phonesText)
    }

    @Test
    fun fields_and_save_are_locked_while_reading() = runTest {
        val repo = FakeRepo()
        val scanner = FakeScanner(CardFields(name = "김민수")).apply { gate = CompletableDeferred() }
        val vm = MyCardViewModel(repo, base, scanner, reader)
        vm.load()
        vm.scan("content://photo/1")
        assertTrue(vm.state.value.scanning)
        assertFalse(vm.state.value.canSave)
        vm.edit { it.copy(name = "읽는 중에 쓴 이름") }
        vm.save()
        assertEquals("", vm.state.value.form.name)
        assertEquals(0, repo.saves)
        scanner.gate!!.complete(Unit)
        advanceUntilIdle()
        assertEquals("김민수", vm.state.value.form.name)
        assertTrue(vm.state.value.canSave)
    }

    @Test
    fun network_failure_can_be_retried_with_the_same_photo() {
        val scanner = FakeScanner(CardFields(name = "김민수")).apply { error = CardError.Network(RuntimeException("끊김")) }
        val vm = MyCardViewModel(FakeRepo(), base, scanner, reader)
        vm.load()
        vm.scan("content://photo/1")
        assertTrue(vm.state.value.canRetryScan)
        assertEquals("서버에 연결하지 못했습니다", vm.state.value.scanError)
        vm.retryScan()
        assertEquals(2, scanner.sent)
        assertEquals("김민수", vm.state.value.form.name)
        assertEquals(null, vm.state.value.scanError)
    }

    @Test
    fun result_with_nothing_to_fill_keeps_card_unchanged_and_explains() {
        val content = CardContent(name = "김교환")
        val repo = FakeRepo().apply { serverCard = MyCard(content, setOf(CardField.NAME), content, TOKEN_A, 1) }
        val vm = MyCardViewModel(repo, base, FakeScanner(CardFields()), reader)
        vm.load()
        vm.scan("content://photo/1")
        val s = vm.state.value
        assertFalse(s.dirty) // QR이 숨지 않는다
        assertEquals("김교환", s.form.name)
        assertEquals("명함에서 칸에 넣을 정보를 찾지 못했습니다. 직접 입력해 주세요", s.scanError)
    }

    @Test
    fun reload_is_ignored_while_reading() = runTest {
        val repo = FakeRepo()
        val scanner = FakeScanner(CardFields(name = "김민수")).apply { gate = CompletableDeferred() }
        val vm = MyCardViewModel(repo, base, scanner, reader)
        vm.load()
        vm.scan("content://photo/1")
        val other = CardContent(name = "다른 폰에서 쓴 이름")
        repo.serverCard = MyCard(other, setOf(CardField.NAME), other, TOKEN_A, 1)
        vm.load()
        scanner.gate!!.complete(Unit)
        advanceUntilIdle()
        assertEquals("김민수", vm.state.value.form.name)
        assertTrue(vm.state.value.dirty)
    }

    @Test
    fun scan_is_hidden_without_scanner() {
        assertFalse(MyCardViewModel(FakeRepo(), base).canScan)
        assertTrue(MyCardViewModel(FakeRepo(), base, FakeScanner(CardFields()), reader).canScan)
    }

    @Test
    fun renew_link_takes_latest_public_fields_from_server() {
        val content = CardContent(name = "김교환", email = "a@example.com")
        val repo = FakeRepo().apply {
            serverCard = MyCard(content, setOf(CardField.NAME, CardField.EMAIL), content, TOKEN_A, 1)
        }
        val vm = MyCardViewModel(repo, base)
        vm.load()
        // 다른 폰에서 이메일을 비공개로 바꿈
        repo.serverCard = repo.serverCard!!.copy(publicFields = setOf(CardField.NAME), version = 2)
        vm.renewLink()
        val s = vm.state.value
        assertEquals(setOf(CardField.NAME), s.publicFields)
        assertEquals(3, s.version)
        assertEquals("$base/c/$TOKEN_B", s.webLink)
    }

    @Test
    fun renew_link_is_refused_while_edits_are_unsaved() {
        val content = CardContent(name = "김교환")
        val repo = FakeRepo().apply { serverCard = MyCard(content, CardField.defaultPublic, content, TOKEN_A, 1) }
        val vm = MyCardViewModel(repo, base)
        vm.load()
        vm.edit { it.copy(title = "부장") }
        vm.renewLink()
        assertEquals("$base/c/$TOKEN_A", vm.state.value.webLink)
    }

    @Test
    fun mutual_request_shows_exchange_done() {
        val repo = FakeRepo().apply { exchangedCardId = "c7" }
        val vm = PreviewViewModel(repo, TOKEN_A, ExchangeChannel.LINK)
        vm.request()
        assertTrue(vm.state.value.sent)
        assertEquals("c7", vm.state.value.exchangedCardId)
        val waiting = PreviewViewModel(FakeRepo(), TOKEN_A, ExchangeChannel.QR)
        waiting.request()
        assertTrue(waiting.state.value.sent)
        assertEquals(null, waiting.state.value.exchangedCardId)
        assertFalse(waiting.state.value.waitingPeer) // QR은 상대 승인을 기다리지 않는다
    }

    @Test
    fun nfc_request_waits_until_peer_also_presses() = runTest {
        // NFC로 맞댄 뒤 내가 먼저 누르면, 상대가 누를 때까지 잠깐씩 확인하다가 교환이 끝나면 알린다
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        val repo = FakeRepo().apply { doneAtCheck = 3 }
        val vm = PreviewViewModel(repo, TOKEN_A, ExchangeChannel.NFC, pollEveryMs = 1_000)
        vm.request()
        runCurrent()
        assertTrue(vm.state.value.waitingPeer)
        assertEquals(null, vm.state.value.exchangedCardId)
        advanceTimeBy(2_500)
        assertEquals(null, vm.state.value.exchangedCardId)
        advanceTimeBy(1_000)
        assertEquals("c9", vm.state.value.exchangedCardId)
        assertFalse(vm.state.value.waitingPeer)
        advanceUntilIdle()
        assertEquals(3, repo.sentChecks) // 끝난 뒤에는 더 묻지 않는다
    }

    @Test
    fun nfc_waiting_stops_after_a_while() = runTest {
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        val repo = FakeRepo()
        val vm = PreviewViewModel(repo, TOKEN_A, ExchangeChannel.NFC, pollEveryMs = 1_000)
        vm.request()
        advanceUntilIdle()
        assertFalse(vm.state.value.waitingPeer)
        assertEquals(null, vm.state.value.exchangedCardId)
        assertEquals(60, repo.sentChecks)
    }
    private val jpeg = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte(), 9)

    private fun savedRepo() = FakeRepo().apply {
        val content = CardContent(name = "김교환")
        serverCard = MyCard(content, CardField.defaultPublic, content, TOKEN_A, 1)
    }

    @Test
    fun photo_needs_saved_card_first() {
        val repo = FakeRepo()
        val vm = MyCardViewModel(repo, base)
        vm.load()
        assertFalse(vm.state.value.canChangePhoto)
        vm.uploadPhoto { jpeg }
        assertEquals(null, repo.photo)
    }

    @Test
    fun photo_upload_keeps_unsaved_edits_and_delete_clears_it() {
        val repo = savedRepo()
        val vm = MyCardViewModel(repo, base)
        vm.load()
        vm.edit { it.copy(title = "부장") }
        vm.uploadPhoto { jpeg }
        val s = vm.state.value
        assertEquals("p4", s.photoId)
        assertTrue(jpeg.contentEquals(s.photo))
        assertEquals("부장", s.form.title) // 저장하지 않은 수정이 남아 있다
        assertTrue(s.dirty)
        assertEquals(1, s.version) // 사진은 판 번호를 바꾸지 않는다
        vm.deletePhoto()
        assertEquals(null, vm.state.value.photoId)
        assertEquals(null, vm.state.value.photo)
        assertEquals(null, repo.photo)
    }

    @Test
    fun photo_error_is_shown_and_photo_is_loaded_on_open() {
        val repo = savedRepo().apply { failPhoto = true }
        val vm = MyCardViewModel(repo, base)
        vm.load()
        vm.uploadPhoto { jpeg }
        assertEquals("JPEG, PNG, WebP 사진만 올릴 수 있습니다", vm.state.value.error)
        assertFalse(vm.state.value.photoBusy)

        val stored = savedRepo().apply {
            serverCard = serverCard!!.copy(photoId = "p1")
            photo = jpeg
        }
        val opened = MyCardViewModel(stored, base)
        opened.load()
        assertTrue(jpeg.contentEquals(opened.state.value.photo))
    }

    @Test
    fun photo_public_choice_is_saved_with_card() {
        val repo = savedRepo()
        val vm = MyCardViewModel(repo, base)
        vm.load()
        assertTrue(vm.state.value.photoPublic)
        vm.togglePhotoPublic(false)
        assertTrue(vm.state.value.dirty)
        // 비공개로 바꾸고 저장하기 전에는 사진을 올릴 수 없다(저장된 "공개"로 보이지 않게)
        assertFalse(vm.state.value.canChangePhoto)
        vm.uploadPhoto { jpeg }
        assertEquals(null, repo.photo)
        vm.save()
        assertTrue(vm.state.value.canChangePhoto)
        assertEquals(false, repo.lastPhotoPublic)
        assertFalse(vm.state.value.photoPublic)
    }

    @Test
    fun preview_and_incoming_show_photo_only_when_server_says_so() {
        val repo = FakeRepo().apply { photo = jpeg }
        val hidden = PreviewViewModel(repo, TOKEN_A, ExchangeChannel.QR)
        hidden.load()
        assertEquals(null, hidden.state.value.photo)
        repo.previewHasPhoto = true
        val shown = PreviewViewModel(repo, TOKEN_A, ExchangeChannel.QR)
        shown.load()
        assertTrue(jpeg.contentEquals(shown.state.value.photo))

        repo.incomingList = listOf(
            IncomingRequest("r1", CardContent(name = "이요청"), "qr", "", "", hasPhoto = true),
            IncomingRequest("r2", CardContent(name = "박비공"), "qr", "", "", hasPhoto = false),
        )
        val incoming = IncomingViewModel(repo)
        incoming.load()
        assertEquals(setOf("r1"), incoming.state.value.photos.keys)
        // 요청한 사람이 사진을 비공개로 바꾸면 다시 불러올 때 사라진다
        repo.incomingList = repo.incomingList.map { it.copy(hasPhoto = false) }
        incoming.load()
        assertEquals(emptySet<String>(), incoming.state.value.photos.keys)
    }
}
