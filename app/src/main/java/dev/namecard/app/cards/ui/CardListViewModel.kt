package dev.namecard.app.cards.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.Card
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

// 화면 계층: 명함 목록 화면의 상태

data class CardListState(
    val loading: Boolean = false,
    val cards: List<Card> = emptyList(),
    val error: String? = null,
)

class CardListViewModel(private val repository: CardRepository) : ViewModel() {
    private val _state = MutableStateFlow(CardListState())
    val state: StateFlow<CardListState> = _state

    /** 화면에 들어올 때마다 부른다. 다른 화면에서 등록·수정·삭제한 결과를 반영하기 위해서다. */
    fun refresh() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val cards = repository.list()
                _state.update { it.copy(loading = false, cards = cards) }
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }
}
