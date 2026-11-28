package dev.namecard.app.relations.data

import android.content.Context
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import dev.namecard.app.relations.domain.DEFAULT_REMINDER_TIME
import dev.namecard.app.relations.domain.ReminderTime
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.concurrent.TimeUnit

// 데이터 계층: 하루 한 번 검사 예약과 알림 시각 보관(폰 안에만 둔다. 폰마다 시각이 다를 수 있다).
// 정확한 시각 알람 권한은 쓰지 않는다. 안드로이드가 배터리 상태에 따라 늦추거나 그날 건너뛸 수 있다.

private const val PREFS = "relation_reminders"
private const val KEY_HOUR = "hour"
private const val KEY_MINUTE = "minute"
private const val KEY_LAST_NOTIFIED = "last_notified"
private const val WORK_NAME = "relation-daily-check"

class ReminderScheduler(private val context: Context) : ReminderTime {
    private val prefs get() = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** 사용자가 고른 알림 시각. 고르지 않았으면 오전 9시. */
    override val time: LocalTime
        get() {
            val p = prefs
            if (!p.contains(KEY_HOUR)) return DEFAULT_REMINDER_TIME
            return LocalTime.of(p.getInt(KEY_HOUR, 9), p.getInt(KEY_MINUTE, 0))
        }

    /** 오늘 이미 알렸는지(같은 날 두 번 깨어나도 한 번만 알린다). */
    fun notifiedOn(day: LocalDate): Boolean = prefs.getString(KEY_LAST_NOTIFIED, null) == day.toString()

    fun markNotified(day: LocalDate) {
        prefs.edit().putString(KEY_LAST_NOTIFIED, day.toString()).apply()
    }

    /**
     * 로그인이 끝나거나 계정이 바뀔 때 "오늘 알렸음" 표시를 지운다. 이 표시는 이전 계정의 것이라,
     * 남겨 두면 같은 날 다른 계정으로 로그인했을 때 그 계정의 알림이 오지 않는다.
     * 알림 시각과 예약은 이 폰의 설정이라 그대로 둔다.
     */
    fun forgetNotified() {
        prefs.edit().remove(KEY_LAST_NOTIFIED).apply()
    }

    /** 앱을 켤 때마다 부른다. 이미 예약돼 있으면 그대로 둔다. */
    fun ensureScheduled() = enqueue(ExistingPeriodicWorkPolicy.KEEP)

    /** 알림 시각을 바꾼다. 다음 검사부터 새 시각으로 돈다. */
    override fun changeTime(newTime: LocalTime) {
        // "오늘 알렸음" 표시는 그대로 둔다. 시각을 바꿔도 같은 날 두 번 알리지 않는다
        prefs.edit().putInt(KEY_HOUR, newTime.hour).putInt(KEY_MINUTE, newTime.minute).apply()
        enqueue(ExistingPeriodicWorkPolicy.CANCEL_AND_REENQUEUE)
    }

    /** 로그아웃·계정 삭제 뒤: 예약과 보관한 시각을 지운다. */
    fun clear() {
        WorkManager.getInstance(context).cancelUniqueWork(WORK_NAME)
        prefs.edit().clear().apply()
    }

    private fun enqueue(policy: ExistingPeriodicWorkPolicy) {
        val request = PeriodicWorkRequestBuilder<ReminderWorker>(1, TimeUnit.DAYS)
            .setInitialDelay(delayUntil(time, LocalDateTime.now()).toMinutes(), TimeUnit.MINUTES)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(WORK_NAME, policy, request)
    }
}

/** now부터 다음 at 시각까지 남은 시간. 이미 지났으면 내일 그 시각까지. */
internal fun delayUntil(at: LocalTime, now: LocalDateTime): Duration {
    var next = now.toLocalDate().atTime(at)
    if (!next.isAfter(now)) next = next.plusDays(1)
    return Duration.between(now, next)
}
