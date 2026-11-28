package dev.namecard.app.relations.domain

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

class RelationRulesTest {
    private val today = LocalDate.of(2026, 12, 1)
    private val top = RelationGroup("t", null, "거래처", 0)
    private val sub = RelationGroup("s", "t", "구매", 0)
    private val family = RelationGroup("f", null, "친인척", 1)

    private fun card(
        id: String = "c",
        groups: List<String> = emptyList(),
        last: LocalDate? = null,
        created: LocalDate = today.minusDays(400),
        setting: PersonSetting = PersonSetting(),
    ) = DigestCard(id, "사람$id", "", created, groups, last, setting)

    private fun digest(
        cards: List<DigestCard>,
        groups: List<RelationGroup> = listOf(top, sub, family),
        prefs: RelationPreferences = RelationPreferences(enabled = true, enabledOn = today.minusDays(300)),
    ) = Digest(today, prefs, groups, cards)

    private fun stateOf(c: DigestCard, groups: List<RelationGroup>, prefs: RelationPreferences = RelationPreferences(enabled = true)) =
        reminderState(c, prefs, groups.associateBy { it.id }, today)

    @Test
    fun precedence_follows_design_table() {
        val all = listOf(top, sub, family)
        val offTop = top.copy(notify = NotifySetting.OFF)
        // 전체 알림 꺼짐이 가장 먼저
        assertEquals(ReminderState.GLOBAL_OFF, stateOf(card(setting = PersonSetting(notify = NotifySetting.ON)), all, RelationPreferences(enabled = false)))
        // 쉬는 날짜까지는 사람별 켬이어도 알리지 않는다. 그 다음 날부터 알린다
        val snoozed = card(setting = PersonSetting(notify = NotifySetting.ON, snoozeUntil = today))
        assertEquals(ReminderState.SNOOZED, stateOf(snoozed, all))
        assertEquals(ReminderState.NOTIFY, reminderState(snoozed, RelationPreferences(enabled = true), all.associateBy { it.id }, today.plusDays(1)))
        // 사람별 끔 > 분류 켬
        assertEquals(ReminderState.MUTED, stateOf(card(groups = listOf("t"), setting = PersonSetting(notify = NotifySetting.OFF)), all))
        // 사람별 켬 > 분류 끔
        assertEquals(ReminderState.NOTIFY, stateOf(card(groups = listOf("t"), setting = PersonSetting(notify = NotifySetting.ON)), listOf(offTop, sub)))
        // 따름: 분류 중 하나라도 켜져 있으면 알림, 모두 꺼지면 알리지 않음
        assertEquals(ReminderState.NOTIFY, stateOf(card(groups = listOf("t", "f")), listOf(offTop, sub, family)))
        assertEquals(ReminderState.MUTED, stateOf(card(groups = listOf("t")), listOf(offTop, sub)))
        // 세부 분류에 설정이 없으면 큰 분류를 따른다
        assertEquals(ReminderState.MUTED, stateOf(card(groups = listOf("s")), listOf(offTop, sub)))
        assertEquals(ReminderState.NOTIFY, stateOf(card(groups = listOf("s")), listOf(offTop, sub.copy(notify = NotifySetting.ON))))
        // 분류가 없는 사람은 기본값(켬)
        assertEquals(ReminderState.NOTIFY, stateOf(card(), all))
    }

    @Test
    fun interval_person_then_shortest_enabled_group_then_default() {
        val prefs = RelationPreferences(enabled = true, defaultIntervalDays = 90)
        val groups = listOf(top.copy(intervalDays = 30), sub, family.copy(intervalDays = 10, notify = NotifySetting.OFF))
        val byId = groups.associateBy { it.id }
        assertEquals(7, intervalDays(card(groups = listOf("t"), setting = PersonSetting(intervalDays = 7)), prefs, byId))
        // 꺼진 분류(친인척 10일)의 기간은 쓰지 않는다. 세부 분류는 큰 분류 기간을 물려받는다
        assertEquals(30, intervalDays(card(groups = listOf("s", "f")), prefs, byId))
        assertEquals(90, intervalDays(card(groups = listOf("f")), prefs, byId))
        assertEquals(90, intervalDays(card(), prefs, byId))
    }

    @Test
    fun base_date_is_latest_of_contact_enabled_and_created() {
        val prefs = RelationPreferences(enabled = true, enabledOn = today.minusDays(10))
        assertEquals(today.minusDays(10), baseDate(card(last = today.minusDays(200)), prefs))
        assertEquals(today.minusDays(3), baseDate(card(last = today.minusDays(3)), prefs))
        assertEquals(today.minusDays(1), baseDate(card(created = today.minusDays(1)), prefs))
    }

    @Test
    fun overdue_list_includes_muted_and_snoozed_but_targets_only_notify() {
        val d = digest(
            listOf(
                card("a", last = today.minusDays(100)),
                card("b", last = today.minusDays(200), setting = PersonSetting(notify = NotifySetting.OFF)),
                card("c", last = today.minusDays(95), setting = PersonSetting(snoozeUntil = today.plusDays(3))),
                card("d", last = today.minusDays(10)),
            ),
        )
        val people = overduePeople(d)
        assertEquals(listOf("b", "a", "c"), people.map { it.card.cardId }) // 오래 넘긴 사람부터
        assertEquals(listOf(ReminderState.MUTED, ReminderState.NOTIFY, ReminderState.SNOOZED), people.map { it.state })
        assertEquals(listOf("a"), reminderTargets(d).map { it.card.cardId })
        assertEquals(10L, people.first { it.card.cardId == "a" }.daysOver)
    }

    @Test
    fun turning_on_does_not_flood_and_list_still_shows_when_off() {
        // 방금 켰으면 켠 날이 기준일이라 아무도 넘기지 않았다
        val justOn = digest(listOf(card("a", last = today.minusDays(500))), prefs = RelationPreferences(enabled = true, enabledOn = today))
        assertTrue(overduePeople(justOn).isEmpty())
        // 꺼 두면 알림은 없고 목록은 보인다(켠 날은 기준에서 뺀다)
        val off = digest(listOf(card("a", last = today.minusDays(500))), prefs = RelationPreferences(enabled = false, enabledOn = today))
        assertEquals(ReminderState.GLOBAL_OFF, overduePeople(off).single().state)
        assertTrue(reminderTargets(off).isEmpty())
    }

    @Test
    fun deleted_group_ids_are_ignored() {
        val c = card(groups = listOf("gone"))
        assertEquals(ReminderState.NOTIFY, stateOf(c, listOf(top)))
    }

    @Test
    fun groups_order_label_and_counts() {
        val groups = listOf(family, sub, top, RelationGroup("s2", "t", "판매", 1))
        assertEquals(listOf("t", "s", "s2", "f"), orderedGroups(groups).map { it.id })
        assertEquals("거래처 > 구매", groupLabel(sub, groups.associateBy { it.id }))
        val cards = listOf(card("a", groups = listOf("s")), card("b", groups = listOf("t", "s2")), card("c", groups = listOf("f")))
        assertEquals(2, cardsLosingGroup("t", groups, cards))
        assertEquals(1, cardsLosingGroup("s", groups, cards))
        assertEquals(setOf("a", "b"), cardIdsInGroup("t", groups, cards))
    }

    @Test
    fun input_checks() {
        assertEquals("분류 이름을 입력해 주세요", checkGroupName("   "))
        assertNull(checkGroupName(" 등산  모임 "))
        assertTrue(checkGroupName("가".repeat(41))!!.contains("40자"))
        assertNull(parseInterval("").getOrThrow())
        assertEquals(30, parseInterval(" 30 ").getOrThrow())
        assertTrue(parseInterval("0").isFailure)
        assertTrue(parseInterval("열흘").isFailure)
    }

    @Test
    fun counts_text_and_reminder_text() {
        assertEquals("전화 2, 회의 1", countsText(mapOf("meeting" to 1, "call" to 2)))
        assertEquals("없음", countsText(emptyMap()))
        val d = digest(listOf(card("a", last = today.minusDays(100)), card("b", last = today.minusDays(120))))
        assertEquals("사람b 님 외 1명에게 연락한 지 오래되었습니다", reminderText(reminderTargets(d)))
        assertEquals("사람a 님에게 연락한 지 100일이 지났습니다", reminderText(reminderTargets(d).filter { it.card.cardId == "a" }))
    }
}
