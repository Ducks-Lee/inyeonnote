package dev.namecard.app.relations.data

import dev.namecard.app.relations.domain.CardRelation
import dev.namecard.app.relations.domain.CardStats
import dev.namecard.app.relations.domain.ContactChannel
import dev.namecard.app.relations.domain.ContactEntry
import dev.namecard.app.relations.domain.ContactLog
import dev.namecard.app.relations.domain.ContactSource
import dev.namecard.app.relations.domain.Digest
import dev.namecard.app.relations.domain.DigestCard
import dev.namecard.app.relations.domain.GroupChange
import dev.namecard.app.relations.domain.GroupsInfo
import dev.namecard.app.relations.domain.NotifySetting
import dev.namecard.app.relations.domain.PersonSetting
import dev.namecard.app.relations.domain.RelationError
import dev.namecard.app.relations.domain.RelationGroup
import dev.namecard.app.relations.domain.RelationPreferences
import dev.namecard.app.relations.domain.RelationRepository
import dev.namecard.app.relations.domain.SettingChange
import io.ktor.client.HttpClient
import io.ktor.client.call.body
import io.ktor.client.request.delete
import io.ktor.client.request.get
import io.ktor.client.request.patch
import io.ktor.client.request.post
import io.ktor.client.request.put
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.http.ContentType
import io.ktor.http.contentType
import io.ktor.http.isSuccess
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDate

// 데이터 계층: 서버의 /relations 주소로 인맥 관리 저장소를 구현한다. HTTP 클라이언트(로그인 토큰 포함)는 shared/ApiClient.kt가 만든다.

@Serializable
internal data class PreferencesDto(
    val enabled: Boolean,
    @SerialName("default_interval_days") val defaultIntervalDays: Int,
    @SerialName("enabled_on") val enabledOn: String? = null,
) {
    fun toDomain() = RelationPreferences(enabled, defaultIntervalDays, enabledOn?.let(LocalDate::parse))
}

@Serializable
internal data class GroupDto(
    val id: String,
    @SerialName("parent_id") val parentId: String? = null,
    val name: String,
    @SerialName("sort_order") val sortOrder: Int = 0,
    @SerialName("interval_days") val intervalDays: Int? = null,
    val notify: String = "follow",
) {
    fun toDomain() = RelationGroup(id, parentId, name, sortOrder, intervalDays, NotifySetting.of(notify))
}

@Serializable
internal data class GroupWithCountDto(
    val id: String,
    @SerialName("parent_id") val parentId: String? = null,
    val name: String,
    @SerialName("sort_order") val sortOrder: Int = 0,
    @SerialName("interval_days") val intervalDays: Int? = null,
    val notify: String = "follow",
    @SerialName("card_count") val cardCount: Int = 0,
) {
    fun toDomain() = RelationGroup(id, parentId, name, sortOrder, intervalDays, NotifySetting.of(notify))
}

@Serializable
internal data class GroupsDto(val preferences: PreferencesDto, val groups: List<GroupWithCountDto> = emptyList()) {
    fun toDomain() = GroupsInfo(preferences.toDomain(), groups.map { it.toDomain() }, groups.associate { it.id to it.cardCount })
}

@Serializable
internal data class SettingDto(
    @SerialName("interval_days") val intervalDays: Int? = null,
    val notify: String = "follow",
    @SerialName("snooze_until") val snoozeUntil: String? = null,
) {
    fun toDomain() = PersonSetting(intervalDays, NotifySetting.of(notify), snoozeUntil?.let(LocalDate::parse))
}

@Serializable
internal data class LogDto(
    val id: String,
    @SerialName("card_id") val cardId: String,
    @SerialName("contacted_on") val contactedOn: String,
    val channel: String,
    val source: String,
) {
    fun toDomain() = ContactLog(id, cardId, LocalDate.parse(contactedOn), ContactChannel.of(channel), ContactSource.of(source))
}

@Serializable
internal data class StatsDto(
    @SerialName("last_contact_on") val lastContactOn: String? = null,
    @SerialName("meeting_count") val meetingCount: Int = 0,
    @SerialName("contacts_3m") val contacts3m: Map<String, Int> = emptyMap(),
    @SerialName("contacts_12m") val contacts12m: Map<String, Int> = emptyMap(),
    @SerialName("notice_count") val noticeCount: Int = 0,
)

@Serializable
internal data class CardRelationDto(
    @SerialName("card_id") val cardId: String,
    @SerialName("group_ids") val groupIds: List<String> = emptyList(),
    val stats: StatsDto,
    val setting: SettingDto,
    @SerialName("recent_logs") val recentLogs: List<LogDto> = emptyList(),
) {
    fun toDomain() = CardRelation(
        cardId,
        groupIds,
        CardStats(
            stats.lastContactOn?.let(LocalDate::parse),
            stats.meetingCount,
            stats.contacts3m,
            stats.contacts12m,
            stats.noticeCount,
        ),
        setting.toDomain(),
        recentLogs.map { it.toDomain() },
    )
}

@Serializable
internal data class DigestCardDto(
    @SerialName("card_id") val cardId: String,
    val name: String = "",
    val company: String = "",
    @SerialName("created_on") val createdOn: String,
    @SerialName("group_ids") val groupIds: List<String> = emptyList(),
    @SerialName("last_contact_on") val lastContactOn: String? = null,
    val setting: SettingDto = SettingDto(),
) {
    fun toDomain() = DigestCard(
        cardId, name, company, LocalDate.parse(createdOn), groupIds, lastContactOn?.let(LocalDate::parse), setting.toDomain(),
    )
}

@Serializable
internal data class DigestDto(
    val today: String,
    val preferences: PreferencesDto,
    val groups: List<GroupDto> = emptyList(),
    val cards: List<DigestCardDto> = emptyList(),
) {
    fun toDomain() = Digest(LocalDate.parse(today), preferences.toDomain(), groups.map { it.toDomain() }, cards.map { it.toDomain() })
}

@Serializable
private data class ErrorDto(val error: ErrorBodyDto)

@Serializable
private data class ErrorBodyDto(val code: String, val message: String)

internal const val MAX_CONTACTS_PER_REQUEST = 500

class ApiRelationRepository(private val client: HttpClient, private val baseUrl: String) : RelationRepository {

    override suspend fun digest(): Digest = send { client.get("relations/digest") }.read<DigestDto>().toDomain()

    override suspend fun groups(): GroupsInfo = send { client.get("relations/groups") }.read<GroupsDto>().toDomain()

    override suspend fun cardRelation(cardId: String): CardRelation =
        send { client.get("relations/cards/$cardId") }.read<CardRelationDto>().toDomain()

    override suspend fun addGroup(name: String, parentId: String?): RelationGroup = send {
        client.post("relations/groups") {
            contentType(ContentType.Application.Json)
            val body = mutableMapOf<String, JsonElement>("name" to JsonPrimitive(name))
            parentId?.let { body["parent_id"] = JsonPrimitive(it) }
            setBody(JsonObject(body))
        }
    }.read<GroupDto>().toDomain()

    override suspend fun updateGroup(id: String, change: GroupChange): RelationGroup = send {
        client.patch("relations/groups/$id") {
            contentType(ContentType.Application.Json)
            setBody(change.toJson())
        }
    }.read<GroupDto>().toDomain()

    override suspend fun deleteGroup(id: String) {
        send { client.delete("relations/groups/$id") }
    }

    override suspend fun setCardGroups(cardId: String, groupIds: List<String>): List<String> = send {
        client.put("relations/cards/$cardId/groups") {
            contentType(ContentType.Application.Json)
            setBody(JsonObject(mapOf("group_ids" to JsonArray(groupIds.map { JsonPrimitive(it) }))))
        }
    }.read<List<String>>()

    // 서버는 한 번에 500건까지 받는다. 나눠 보내고, 기록 번호는 그대로 두어 다시 보내도 한 번만 남게 한다
    override suspend fun addContacts(entries: List<ContactEntry>): List<ContactLog> =
        entries.chunked(MAX_CONTACTS_PER_REQUEST).flatMap { chunk ->
            send {
                client.post("relations/contacts") {
                    contentType(ContentType.Application.Json)
                    setBody(JsonObject(mapOf("entries" to JsonArray(chunk.map { it.toJson() }))))
                }
            }.read<List<LogDto>>().map { it.toDomain() }
        }

    override suspend fun deleteContact(id: String) {
        send { client.delete("relations/contacts/$id") }
    }

    override suspend fun updateSetting(cardId: String, change: SettingChange): PersonSetting = send {
        client.patch("relations/cards/$cardId/setting") {
            contentType(ContentType.Application.Json)
            setBody(change.toJson())
        }
    }.read<SettingDto>().toDomain()

    override suspend fun updatePreferences(enabled: Boolean?, defaultIntervalDays: Int?): RelationPreferences = send {
        client.patch("relations/preferences") {
            contentType(ContentType.Application.Json)
            val body = mutableMapOf<String, JsonElement>()
            enabled?.let { body["enabled"] = JsonPrimitive(it) }
            defaultIntervalDays?.let { body["default_interval_days"] = JsonPrimitive(it) }
            setBody(JsonObject(body))
        }
    }.read<PreferencesDto>().toDomain()

    /** 요청을 보내고, 실패는 모두 RelationError로 바꾼다. 코루틴 취소는 그대로 넘긴다. */
    private suspend fun send(request: suspend () -> HttpResponse): HttpResponse {
        if (baseUrl.isBlank()) throw RelationError.Server(0, "서버 주소가 설정되지 않았습니다")
        val response = try {
            request()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw RelationError.Network(e)
        }
        if (!response.status.isSuccess()) throw errorOf(response)
        return response
    }

    private suspend inline fun <reified T> HttpResponse.read(): T = try {
        body<T>()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        throw RelationError.Server(status.value, "서버 응답을 읽지 못했습니다")
    }

    private suspend fun errorOf(response: HttpResponse): RelationError {
        val status = response.status.value
        val body = try {
            response.body<ErrorDto>().error
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            null
        }
        val message = body?.message ?: "서버 오류($status)"
        return when (status) {
            422 -> RelationError.Invalid(message)
            404 -> RelationError.NotFound(message)
            else -> RelationError.Server(status, message)
        }
    }
}

internal fun ContactEntry.toJson() = JsonObject(
    mapOf(
        "id" to JsonPrimitive(id),
        "card_id" to JsonPrimitive(cardId),
        "contacted_on" to JsonPrimitive(contactedOn.toString()),
        "channel" to JsonPrimitive(channel.wire),
        "source" to JsonPrimitive(source.wire),
    ),
)

// 보낸 칸만 바꾼다. 지우기(clear…)는 null을 보낸다
internal fun SettingChange.toJson(): JsonObject {
    val map = mutableMapOf<String, JsonElement>()
    if (clearInterval) map["interval_days"] = JsonNull else intervalDays?.let { map["interval_days"] = JsonPrimitive(it) }
    notify?.let { map["notify"] = JsonPrimitive(it.wire) }
    if (clearSnooze) map["snooze_until"] = JsonNull else snoozeUntil?.let { map["snooze_until"] = JsonPrimitive(it.toString()) }
    return JsonObject(map)
}

internal fun GroupChange.toJson(): JsonObject {
    val map = mutableMapOf<String, JsonElement>()
    name?.let { map["name"] = JsonPrimitive(it) }
    if (clearInterval) map["interval_days"] = JsonNull else intervalDays?.let { map["interval_days"] = JsonPrimitive(it) }
    notify?.let { map["notify"] = JsonPrimitive(it.wire) }
    return JsonObject(map)
}
