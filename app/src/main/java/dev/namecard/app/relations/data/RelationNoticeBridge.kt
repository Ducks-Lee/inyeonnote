package dev.namecard.app.relations.data

import dev.namecard.app.notices.domain.NoticeGroup
import dev.namecard.app.notices.domain.NoticeRelations
import dev.namecard.app.relations.domain.ContactChannel
import dev.namecard.app.relations.domain.ContactEntry
import dev.namecard.app.relations.domain.ContactSource
import dev.namecard.app.relations.domain.RelationRepository
import dev.namecard.app.relations.domain.cardIdsInGroup
import dev.namecard.app.relations.domain.groupLabel
import dev.namecard.app.relations.domain.orderedGroups
import java.time.LocalDate

// 데이터 계층: 공지 기능이 바라는 약속(NoticeRelations)을 인맥 관리 저장소로 구현한다.
// 공지는 분류로 받을 사람을 고르고, 보냈다고 체크한 사람을 수단 "공지"로 기록한다(마지막 연락일에는 넣지 않음).

class RelationNoticeBridge(
    private val relations: RelationRepository,
    private val today: () -> LocalDate = { LocalDate.now() },
) : NoticeRelations {

    /** 명함이 한 장이라도 든 분류만. 큰 분류는 세부 분류에 든 명함까지 포함한다. */
    override suspend fun groups(): List<NoticeGroup> {
        val digest = relations.digest()
        val byId = digest.groups.associateBy { it.id }
        return orderedGroups(digest.groups).mapNotNull { g ->
            val ids = cardIdsInGroup(g.id, digest.groups, digest.cards)
            if (ids.isEmpty()) null else NoticeGroup(g.id, groupLabel(g, byId), ids)
        }
    }

    override suspend fun logSent(entryIds: Map<String, String>) {
        if (entryIds.isEmpty()) return
        val day = today()
        relations.addContacts(
            entryIds.map { (cardId, id) -> ContactEntry(id, cardId, day, ContactChannel.NOTICE, ContactSource.NOTICE) },
        )
    }
}
