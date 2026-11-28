package dev.namecard.app.relations.data

import androidx.core.app.NotificationManagerCompat
import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import dev.namecard.app.MainActivity
import dev.namecard.app.NamecardApplication
import dev.namecard.app.relations.domain.ContactChannel
import dev.namecard.app.relations.domain.ContactEntry
import dev.namecard.app.relations.domain.ContactSource
import dev.namecard.app.relations.domain.RelationError
import dev.namecard.app.relations.domain.SNOOZE_DAYS
import dev.namecard.app.relations.domain.SettingChange
import dev.namecard.app.relations.domain.reminderTargets
import dev.namecard.app.relations.domain.reminderText
import java.time.LocalDate
import java.util.UUID

// 데이터 계층: 하루 한 번 깨어나 계산 자료를 받아 알릴 사람을 고르고, 묶음 알림 하나를 띄운다.
// 알림의 [연락함]과 [1주 뒤 다시]는 앱을 열지 않고 아래 수신기가 처리한다.

private const val CHANNEL_ID = "relation_reminders"
private const val NOTIFICATION_ID = 7201
private const val ACTION_CONTACTED = "dev.namecard.app.relations.CONTACTED"
private const val ACTION_SNOOZE = "dev.namecard.app.relations.SNOOZE"
private const val EXTRA_CARD_IDS = "card_ids"

/** 알림을 누르면 "오래 연락 안 한 사람" 화면을 연다. MainActivity가 이 값을 본다. */
const val EXTRA_OPEN_OVERDUE = "dev.namecard.app.relations.OPEN_OVERDUE"

class ReminderWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as NamecardApplication
        val scheduler = app.reminderScheduler
        // 로그인하지 않았으면 할 일이 없다. 다음 날 다시 깨어난다
        if (app.sessionHolder.currentToken() == null) return Result.success()
        val digest = try {
            app.relationRepository.digest()
        } catch (_: RelationError.Network) {
            return Result.retry()
        } catch (_: RelationError) {
            return Result.success()
        }
        if (scheduler.notifiedOn(digest.today)) return Result.success()
        val targets = reminderTargets(digest)
        if (targets.isEmpty()) return Result.success()
        if (showReminder(applicationContext, reminderText(targets), targets.map { it.card.cardId })) {
            scheduler.markNotified(digest.today)
        }
        return Result.success()
    }
}

/** 알림을 띄울 수 있는지. 안드로이드 13부터는 사용자가 허락해야 하고, 폰 설정에서 앱 알림을 끈 경우도 막힌다. */
fun canNotify(context: Context): Boolean {
    val permitted = Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
        context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
    return permitted && NotificationManagerCompat.from(context).areNotificationsEnabled()
}

private fun showReminder(context: Context, text: String, cardIds: List<String>): Boolean {
    if (!canNotify(context)) return false
    val manager = context.getSystemService(NotificationManager::class.java) ?: return false
    manager.createNotificationChannel(
        NotificationChannel(CHANNEL_ID, "연락 알림", NotificationManager.IMPORTANCE_DEFAULT).apply {
            description = "오래 연락하지 않은 사람을 하루 한 번 알려 줍니다"
        },
    )
    val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    val open = PendingIntent.getActivity(
        context, 0,
        Intent(context, MainActivity::class.java).putExtra(EXTRA_OPEN_OVERDUE, true)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
        flags,
    )
    fun action(name: String, code: Int) = PendingIntent.getBroadcast(
        context, code,
        Intent(context, ReminderActionReceiver::class.java).setAction(name).putExtra(EXTRA_CARD_IDS, cardIds.toTypedArray()),
        flags,
    )
    val title = "연락할 사람 ${cardIds.size}명"
    // 잠금 화면에는 이름을 가리고 사람 수만 보인다
    val lockScreen = android.app.Notification.Builder(context, CHANNEL_ID)
        .setSmallIcon(android.R.drawable.ic_popup_reminder)
        .setContentTitle(title)
        .setContentText("앱을 열어 확인해 주세요")
        .build()
    val notification = android.app.Notification.Builder(context, CHANNEL_ID)
        .setSmallIcon(android.R.drawable.ic_popup_reminder)
        .setContentTitle(title)
        .setContentText(text)
        .setContentIntent(open)
        .setAutoCancel(true)
        .setVisibility(android.app.Notification.VISIBILITY_PRIVATE)
        .setPublicVersion(lockScreen)
        .addAction(android.app.Notification.Action.Builder(null, "연락함", action(ACTION_CONTACTED, 1)).build())
        .addAction(android.app.Notification.Action.Builder(null, "1주 뒤 다시", action(ACTION_SNOOZE, 2)).build())
        .build()
    manager.notify(NOTIFICATION_ID, notification)
    return true
}

/** 로그아웃하거나 계정이 바뀌면 띄워 둔 연락 알림을 지운다(이전 계정의 이름이 남지 않게). */
fun cancelReminder(context: Context) {
    context.getSystemService(NotificationManager::class.java)?.cancel(NOTIFICATION_ID)
}

/**
 * 알림 버튼을 받아 한 번만 도는 예약 작업에 넘긴다. 사람이 많거나 인터넷이 느려도 시간 제한에 걸리지 않게 하기 위해서다.
 * 알림은 서버에 쓴 뒤에 지운다.
 */
class ReminderActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val ids = intent.getStringArrayExtra(EXTRA_CARD_IDS)?.toList().orEmpty()
        val action = intent.action
        if (ids.isEmpty() || (action != ACTION_CONTACTED && action != ACTION_SNOOZE)) return
        val request = OneTimeWorkRequestBuilder<ReminderActionWorker>()
            .setInputData(workDataOf(KEY_ACTION to action, KEY_IDS to ids.toTypedArray(), KEY_DAY to LocalDate.now().toString()))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(context).enqueue(request)
    }
}

private const val KEY_ACTION = "action"
private const val KEY_IDS = "ids"
private const val KEY_DAY = "day"

/**
 * [연락함]: 알림에 든 사람 모두에게 누른 날, 수단 "기타"로 기록한다. 기록 번호는 누를 때 한 번 정해 다시 시도해도 한 번만 남는다.
 * [1주 뒤 다시]: 알림에 든 사람 모두를 7일 동안 알리지 않는다.
 */
class ReminderActionWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as NamecardApplication
        if (app.sessionHolder.currentToken() == null) return Result.success()
        val ids = inputData.getStringArray(KEY_IDS)?.toList().orEmpty()
        val day = inputData.getString(KEY_DAY)?.let(LocalDate::parse) ?: LocalDate.now()
        return try {
            when (inputData.getString(KEY_ACTION)) {
                ACTION_CONTACTED -> app.relationRepository.addContacts(
                    // 같은 작업을 다시 돌려도 같은 번호가 나오게 작업 번호와 명함 번호로 만든다
                    ids.map { ContactEntry(UUID.nameUUIDFromBytes("$id:$it".toByteArray()).toString(), it, day, ContactChannel.OTHER, ContactSource.MANUAL) },
                )
                ACTION_SNOOZE -> ids.forEach {
                    app.relationRepository.updateSetting(it, SettingChange(snoozeUntil = day.plusDays(SNOOZE_DAYS)))
                }
            }
            cancelReminder(applicationContext)
            Result.success()
        } catch (_: RelationError.Network) {
            Result.retry()
        } catch (_: RelationError) {
            // 서버가 거절하면(그사이 지운 명함 등) 알림을 남겨 둔다. 앱의 목록 화면에서 다시 처리할 수 있다
            Result.success()
        }
    }
}
