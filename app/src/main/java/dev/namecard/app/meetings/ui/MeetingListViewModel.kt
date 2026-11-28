package dev.namecard.app.meetings.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.meetings.domain.Meeting
import dev.namecard.app.meetings.domain.MeetingError
import dev.namecard.app.meetings.domain.MeetingRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

// 화면 계층: 회의 목록. 전체 목록 화면과 명함 상세 화면의 "이 사람과 한 회의"가 함께 쓴다.

data class MeetingListState(
    val loading: Boolean = false,
    val meetings: List<Meeting> = emptyList(),
    val names: Map<String, String> = emptyMap(), // 명함 번호 → 보여 줄 이름
    val error: String? = null,
) {
    fun attendeeNames(m: Meeting): String = m.attendeeIds.mapNotNull { names[it] }.joinToString(", ")
}

class MeetingListViewModel(
    private val cardId: String?, // 있으면 그 명함이 참석한 회의만
    private val meetings: MeetingRepository,
    private val cards: CardRepository,
) : ViewModel() {
    private val _state = MutableStateFlow(MeetingListState())
    val state: StateFlow<MeetingListState> = _state

    /** 화면에 들어올 때마다 부른다(회의를 쓰거나 고치고 돌아온 경우 포함). */
    fun refresh() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val found = meetings.list(cardId)
                _state.update { it.copy(loading = false, meetings = found) }
            } catch (e: MeetingError) {
                _state.update { it.copy(loading = false, error = "회의 기록을 불러오지 못했습니다: ${e.message}") }
                return@launch
            }
            // 참석자 이름은 명함 목록에서 찾는다. 불러오지 못하면 이름만 빼고 보여 준다
            try {
                val names = cards.list().associate { it.id to it.fields.nameWithCompany }
                _state.update { it.copy(names = names) }
            } catch (_: CardError) {
            }
        }
    }
}
