package dev.namecard.app.relations.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.relations.domain.ContactChannel
import dev.namecard.app.relations.domain.ContactEntry
import dev.namecard.app.relations.domain.ContactSource
import dev.namecard.app.relations.domain.Digest
import dev.namecard.app.relations.domain.GroupChange
import dev.namecard.app.relations.domain.OverduePerson
import dev.namecard.app.relations.domain.RelationError
import dev.namecard.app.relations.domain.RelationGroup
import dev.namecard.app.relations.domain.RelationRepository
import dev.namecard.app.relations.domain.ReminderTime
import dev.namecard.app.relations.domain.SNOOZE_DAYS
import dev.namecard.app.relations.domain.SettingChange
import dev.namecard.app.relations.domain.cardIdsInGroup
import dev.namecard.app.relations.domain.cardsLosingGroup
import dev.namecard.app.relations.domain.checkGroupName
import dev.namecard.app.relations.domain.overduePeople
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID

// 화면 계층: 인맥 관리 설정 화면(알림 켬·기본 기간·알림 시각, 분류 편집), "오래 연락 안 한 사람" 화면,
// 명함 목록의 분류 거르기. 셋 다 서버의 계산 자료(digest)를 바탕으로 한다.

data class RelationHomeState(
    val loading: Boolean = false,
    val digest: Digest? = null,
    val reminderTime: LocalTime = LocalTime.of(9, 0),
    val busy: Boolean = false,
    val error: String? = null,
    val message: String? = null,
) {
    val groups: List<RelationGroup> get() = digest?.groups.orEmpty()

    /** 분류별로 붙은 명함 수(세부 분류는 자기 수만). */
    fun cardCount(groupId: String): Int = digest?.cards?.count { groupId in it.groupIds } ?: 0

    /** 이 분류를 지우면 분류가 빠지는 명함 수(큰 분류면 세부 분류에 든 명함까지). */
    fun losing(groupId: String): Int = digest?.let { cardsLosingGroup(groupId, it.groups, it.cards) } ?: 0
}

class RelationHomeViewModel(private val relations: RelationRepository, private val reminder: ReminderTime) : ViewModel() {
    private val _state = MutableStateFlow(RelationHomeState(reminderTime = reminder.time))
    val state: StateFlow<RelationHomeState> = _state

    fun refresh() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                // 기본 분류 목록은 분류 목록을 처음 열 때 서버가 만든다. 계산 자료보다 먼저 부른다
                relations.groups()
                val digest = relations.digest()
                _state.update { it.copy(loading = false, digest = digest) }
            } catch (e: RelationError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    fun setEnabled(enabled: Boolean) = act { relations.updatePreferences(enabled = enabled) }

    /** 기본 기간을 바꾼다. 문제가 있으면 문장을 돌려주고 보내지 않는다. */
    fun setDefaultInterval(days: Int) = act { relations.updatePreferences(defaultIntervalDays = days) }

    fun setReminderTime(time: LocalTime) {
        reminder.changeTime(time)
        _state.update { it.copy(reminderTime = time, message = "알림 시각을 ${time}(으)로 바꿨습니다. 폰 상태에 따라 조금 늦을 수 있습니다.") }
    }

    fun addGroup(name: String, parentId: String?): String? {
        checkGroupName(name)?.let { return it }
        act { relations.addGroup(name.trim(), parentId) }
        return null
    }

    /** 분류를 고친다(이름, 기간, 켜짐을 한 번에). newName이 null이면 이름은 그대로. 이름에 문제가 있으면 문장을 돌려준다. */
    fun changeGroup(id: String, newName: String?, change: GroupChange): String? {
        if (newName != null) checkGroupName(newName)?.let { return it }
        act { relations.updateGroup(id, change.copy(name = newName?.trim())) }
        return null
    }

    fun deleteGroup(id: String) = act { relations.deleteGroup(id) }

    fun notificationDenied() = _state.update {
        it.copy(message = "알림 권한이 없어 알림을 띄울 수 없습니다. 폰 설정의 앱 알림에서 켤 수 있습니다. 목록 화면은 그대로 볼 수 있습니다.")
    }

    fun messageShown() = _state.update { it.copy(message = null) }

    private fun act(block: suspend () -> Unit) {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true) }
        viewModelScope.launch {
            try {
                block()
                val digest = relations.digest()
                _state.update { it.copy(digest = digest) }
            } catch (e: RelationError) {
                _state.update { it.copy(message = e.message) }
            } finally {
                _state.update { it.copy(busy = false) }
            }
        }
    }
}

data class OverdueState(
    val loading: Boolean = false,
    val people: List<OverduePerson> = emptyList(),
    val enabled: Boolean = false,
    val busy: Boolean = false,
    val error: String? = null,
    val message: String? = null,
)

class OverdueViewModel(
    private val relations: RelationRepository,
    private val today: () -> LocalDate = { LocalDate.now() },
    private val newId: () -> String = { UUID.randomUUID().toString() },
) : ViewModel() {
    private val _state = MutableStateFlow(OverdueState())
    val state: StateFlow<OverdueState> = _state

    fun refresh() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                load()
                _state.update { it.copy(loading = false) }
            } catch (e: RelationError) {
                _state.update { it.copy(loading = false, error = e.message) }
            }
        }
    }

    /** [연락함]: 오늘 연락했다고 남긴다(수단은 고른 것). */
    fun contacted(cardId: String, channel: ContactChannel) = act("연락을 기록했습니다.") {
        relations.addContacts(listOf(ContactEntry(newId(), cardId, today(), channel, ContactSource.MANUAL)))
    }

    /** [1주 뒤 다시]: 7일 동안 알리지 않는다. 목록에는 "잠시 쉼"으로 남는다. */
    fun snooze(cardId: String) = act("7일 동안 알리지 않습니다.") {
        relations.updateSetting(cardId, SettingChange(snoozeUntil = today().plusDays(SNOOZE_DAYS)))
    }

    fun messageShown() = _state.update { it.copy(message = null) }

    private suspend fun load() {
        val digest = relations.digest()
        // 계산은 폰의 오늘 날짜로 한다(알림과 같은 기준)
        _state.update { it.copy(people = overduePeople(digest, today()), enabled = digest.preferences.enabled) }
    }

    private fun act(done: String, block: suspend () -> Unit) {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true) }
        viewModelScope.launch {
            try {
                block()
                load()
                _state.update { it.copy(message = done) }
            } catch (e: RelationError) {
                _state.update { it.copy(message = e.message) }
            } finally {
                _state.update { it.copy(busy = false) }
            }
        }
    }
}

/** 명함 목록의 분류 거르기. selected가 없으면 모든 명함을 보인다. */
data class GroupFilterState(
    val digest: Digest? = null,
    val selected: String? = null,
) {
    val groups: List<RelationGroup> get() = digest?.groups.orEmpty()

    /** 보일 명함 번호. 거르지 않으면 null. */
    val allowedIds: Set<String>?
        get() {
            val d = digest ?: return null
            val g = selected ?: return null
            return cardIdsInGroup(g, d.groups, d.cards)
        }
}

class GroupFilterViewModel(private val relations: RelationRepository) : ViewModel() {
    private val _state = MutableStateFlow(GroupFilterState())
    val state: StateFlow<GroupFilterState> = _state

    /** 목록 화면에 들어올 때마다 부른다. 불러오지 못하면 거르기만 숨기고 명함 목록은 그대로 보인다. */
    fun refresh() {
        viewModelScope.launch {
            try {
                val digest = relations.digest()
                _state.update { s ->
                    s.copy(digest = digest, selected = s.selected?.takeIf { id -> digest.groups.any { it.id == id } })
                }
            } catch (_: RelationError) {
            }
        }
    }

    fun select(groupId: String?) = _state.update { it.copy(selected = groupId) }
}
