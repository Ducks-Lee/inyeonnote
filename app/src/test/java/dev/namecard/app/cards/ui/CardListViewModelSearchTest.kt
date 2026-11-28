package dev.namecard.app.cards.ui

import dev.namecard.app.cards.domain.CardFields
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class CardListViewModelSearchTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val repo = FakeCardRepository()

    @Before fun setUp() = Dispatchers.setMain(dispatcher)
    @After fun tearDown() = Dispatchers.resetMain()

    @Test
    fun search_filters_list_and_clearing_shows_all_again() = runTest {
        repo.create(CardFields(name = "김민수", company = "A회사"), emptyList(), "k1")
        repo.create(CardFields(name = "이영희", company = "B회사"), emptyList(), "k2")
        val vm = CardListViewModel(repo, dispatcher, dispatcher)
        vm.refresh()

        vm.changeQuery("b회사")
        assertEquals(listOf("이영희"), vm.state.value.visibleCards.map { it.fields.name })

        vm.changeQuery("없는 사람")
        assertEquals(emptyList<String>(), vm.state.value.visibleCards.map { it.fields.name })

        vm.changeQuery("")
        assertEquals(2, vm.state.value.visibleCards.size)
    }

    @Test
    fun search_keeps_working_after_list_is_reloaded() = runTest {
        repo.create(CardFields(name = "김민수"), emptyList(), "k1")
        val vm = CardListViewModel(repo, dispatcher, dispatcher)
        vm.refresh()
        vm.changeQuery("이영희")
        repo.create(CardFields(name = "이영희"), emptyList(), "k2")

        vm.refresh()

        assertEquals(listOf("이영희"), vm.state.value.visibleCards.map { it.fields.name })
    }
}
