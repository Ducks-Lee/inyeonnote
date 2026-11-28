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

// 화면 계층: 명함 상세 화면의 상태

data class CardDetailState(
    val loading: Boolean = false,
    val card: Card? = null,
    val error: String? = null,
    val busy: Boolean = false,
    val deleted: Boolean = false,
)

class CardDetailViewModel(private val id: String, private val repository: CardRepository) : ViewModel() {
    private val _state = MutableStateFlow(CardDetailState())
    val state: StateFlow<CardDetailState> = _state

    /** 화면에 들어올 때마다 부른다(수정하고 돌아온 경우 포함). */
    fun refresh() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val card = repository.get(id)
                _state.update { it.copy(loading = false, card = card) }
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    fun delete() {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true, error = null) }
        viewModelScope.launch {
            try {
                repository.delete(id)
                _state.update { it.copy(busy = false, deleted = true) }
            } catch (e: CardError.NotFound) {
                // 이미 지워졌으면 지운 것과 같다
                _state.update { it.copy(busy = false, deleted = true) }
            } catch (e: CardError) {
                _state.update { it.copy(busy = false, error = e.message) }
            }
        }
    }
}
