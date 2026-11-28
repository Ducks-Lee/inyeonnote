package dev.namecard.app.exchange.ui

import dev.namecard.app.exchange.domain.CardContent
import dev.namecard.app.exchange.domain.CardField
import dev.namecard.app.exchange.domain.CardPreview
import dev.namecard.app.exchange.domain.ExchangeChannel
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.exchange.domain.ExchangeRepository
import dev.namecard.app.exchange.domain.IncomingRequest
import dev.namecard.app.exchange.domain.MyCard
import dev.namecard.app.exchange.domain.onlyPublic
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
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

    override suspend fun saveMyCard(content: CardContent, publicFields: Set<CardField>, expectedVersion: Int?): MyCard {
        saves++
        val saved = MyCard(content, publicFields, content.onlyPublic(publicFields), TOKEN_A, (serverCard?.version ?: 0) + 1)
        serverCard = saved
        return saved
    }

    override suspend fun renewLink(): MyCard = serverCard!!.copy(linkToken = TOKEN_B, version = serverCard!!.version + 1)
        .also { serverCard = it }

    override suspend fun preview(token: String): CardPreview = throw NotImplementedError()

    var exchangedCardId: String? = null

    override suspend fun requestExchange(token: String, channel: ExchangeChannel): String? = exchangedCardId

    override suspend fun incoming(): List<IncomingRequest> = emptyList()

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
    }
}
