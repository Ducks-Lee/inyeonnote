package dev.namecard.app.relations.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dev.namecard.app.cards.domain.CardError
import dev.namecard.app.cards.domain.CardFields
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.relations.domain.CardRelation
import dev.namecard.app.relations.domain.ContactChannel
import dev.namecard.app.relations.domain.ContactEntry
import dev.namecard.app.relations.domain.ContactSource
import dev.namecard.app.relations.domain.RelationError
import dev.namecard.app.relations.domain.RelationGroup
import dev.namecard.app.relations.domain.RelationRepository
import dev.namecard.app.relations.domain.SettingChange
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.util.UUID

// 화면 계층: 명함 화면 아래 "인맥 관리" 칸의 상태. 분류 붙이기, 연락 버튼과 기록, 연락 숫자, 사람별 알림 설정.

/** 방금 남긴 연락 기록. 아래 안내에 [취소]를 붙인다. */
data class LoggedContact(val logId: String, val channel: ContactChannel)

data class CardRelationState(
    val loading: Boolean = false,
    val fields: CardFields? = null,
    val relation: CardRelation? = null,
    val groups: List<RelationGroup> = emptyList(),
    val error: String? = null,
    val busy: Boolean = false,
    /** 방금 남긴 기록(취소할 수 있게 안내한다). */
    val justLogged: LoggedContact? = null,
    /** 한 번 보여 줄 안내. */
    val message: String? = null,
) {
    val groupById: Map<String, RelationGroup> get() = groups.associateBy { it.id }
}

class CardRelationViewModel(
    private val cardId: String,
    private val relations: RelationRepository,
    private val cards: CardRepository,
    private val today: () -> LocalDate = { LocalDate.now() },
    private val newId: () -> String = { UUID.randomUUID().toString() },
) : ViewModel() {
    private val _state = MutableStateFlow(CardRelationState())
    val state: StateFlow<CardRelationState> = _state

    /** 화면에 들어올 때마다 부른다(회의를 쓰고 돌아온 경우 등). */
    fun refresh() {
        _state.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val fields = cards.get(cardId).fields
                val relation = relations.cardRelation(cardId)
                val groups = relations.groups().groups
                _state.update { it.copy(loading = false, fields = fields, relation = relation, groups = groups) }
            } catch (e: CardError) {
                _state.update { it.copy(loading = false, error = e.message) }
            } catch (e: RelationError) {
                _state.update { it.copy(loading = false, error = "인맥 관리 정보를 불러오지 못했습니다: ${e.message}") }
            }
        }
    }

    /**
     * 연락 기록을 남긴다. source가 BUTTON이면 명함 화면 버튼으로 다른 앱을 열었다 돌아온 경우다.
     * 실제로 연락하지 않았으면 안내의 [취소]로 지운다.
     */
    fun logContact(channel: ContactChannel, source: ContactSource, on: LocalDate = today()) {
        val entry = ContactEntry(newId(), cardId, on, channel, source)
        launchBusy {
            relations.addContacts(listOf(entry))
            _state.update { it.copy(justLogged = LoggedContact(entry.id, channel)) }
            reload()
        }
    }

    /** [취소]: 방금 남긴 기록을 지운다. */
    fun cancelLogged() {
        // 처리 중에는 [취소] 버튼이 막혀 있다. 안내는 지우기에 성공한 뒤에 닫는다
        val logged = _state.value.justLogged ?: return
        launchBusy {
            try {
                relations.deleteContact(logged.logId)
            } catch (_: RelationError.NotFound) {
                // 이미 지워졌으면 할 일이 없다
            }
            _state.update { it.copy(justLogged = null, message = "연락 기록을 지웠습니다.") }
            reload()
        }
    }

    fun loggedShown() = _state.update { it.copy(justLogged = null) }

    fun deleteLog(logId: String) = launchBusy {
        try {
            relations.deleteContact(logId)
        } catch (_: RelationError.NotFound) {
        }
        reload()
    }

    fun setGroups(groupIds: List<String>) = launchBusy {
        relations.setCardGroups(cardId, groupIds)
        reload()
    }

    fun updateSetting(change: SettingChange) = launchBusy {
        relations.updateSetting(cardId, change)
        reload()
    }

    fun messageShown() = _state.update { it.copy(message = null) }

    private suspend fun reload() {
        val relation = relations.cardRelation(cardId)
        _state.update { it.copy(relation = relation) }
    }

    private fun launchBusy(block: suspend () -> Unit) {
        if (_state.value.busy) return
        _state.update { it.copy(busy = true) }
        viewModelScope.launch {
            try {
                block()
            } catch (e: RelationError) {
                _state.update { it.copy(message = e.message) }
            } finally {
                _state.update { it.copy(busy = false) }
            }
        }
    }
}
