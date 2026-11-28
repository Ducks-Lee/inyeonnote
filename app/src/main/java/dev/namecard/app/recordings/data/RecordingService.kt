package dev.namecard.app.recordings.data

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.MediaRecorder
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import android.util.Log
import dev.namecard.app.MainActivity
import dev.namecard.app.recordings.domain.ActiveRecording
import dev.namecard.app.recordings.domain.AudioRecorder
import dev.namecard.app.recordings.domain.MAX_RECORDING_SECONDS
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.io.File

// 데이터 계층: 회의 녹음기. 앞에서 도는 서비스(알림이 떠 있는 서비스)라 화면을 끄거나 다른 앱으로 가도 녹음이 이어진다.
// 형식: AAC, 한 채널, 16kHz, 32kbps, .m4a(결정 기록 009). 3시간이 되면 스스로 멈춘다.
// 멈추면 파일을 올리기 작업(RecordingUploadWorker)에 맡긴다.

private const val TAG = "RecordingService"
private const val CHANNEL_ID = "meeting_recording"
private const val NOTIFICATION_ID = 7301
private const val ACTION_START = "dev.namecard.app.recordings.START"
private const val ACTION_STOP = "dev.namecard.app.recordings.STOP"
private const val EXTRA_MEETING_ID = "meeting_id"

/** 녹음 파일 위치. 앱 전용 폴더라 다른 앱이 읽지 못하고, 올리면 지운다. */
internal fun recordingFile(context: Context, meetingId: String): File =
    File(File(context.filesDir, "recordings").apply { mkdirs() }, "$meetingId.m4a")

/** 화면이 쓰는 녹음기 창구. 실제 녹음은 서비스가 하고, 지금 상태는 여기 하나에 모은다. */
class ServiceAudioRecorder(private val context: Context) : AudioRecorder {
    override val active: StateFlow<ActiveRecording?> = RecordingState.active

    override fun start(meetingId: String) {
        if (RecordingState.active.value != null) return
        val intent = Intent(context, RecordingService::class.java).setAction(ACTION_START).putExtra(EXTRA_MEETING_ID, meetingId)
        context.startForegroundService(intent)
    }

    override fun stop() {
        if (RecordingState.active.value == null) return
        context.startService(Intent(context, RecordingService::class.java).setAction(ACTION_STOP))
    }
}

/** 앱 프로세스 안에서 하나뿐인 녹음 상태. */
internal object RecordingState {
    private val _active = MutableStateFlow<ActiveRecording?>(null)
    val active: StateFlow<ActiveRecording?> = _active.asStateFlow()
    fun set(value: ActiveRecording?) { _active.value = value }
}

class RecordingService : Service() {
    private var recorder: MediaRecorder? = null
    private var current: ActiveRecording? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_START -> intent.getStringExtra(EXTRA_MEETING_ID)?.let(::begin) ?: stopSelf()
            ACTION_STOP -> finish()
            // 시스템이 서비스를 다시 만들면(녹음기는 이미 사라짐) 그대로 끝낸다
            else -> stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun begin(meetingId: String) {
        if (current != null) return
        // 앞에서 도는 서비스는 시작 몇 초 안에 알림을 띄워야 한다. 녹음기를 열기 전에 먼저 띄운다
        val notification = notification()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
        val file = recordingFile(this, meetingId)
        val mr = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) MediaRecorder(this) else @Suppress("DEPRECATION") MediaRecorder()
        try {
            mr.setAudioSource(MediaRecorder.AudioSource.MIC)
            mr.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            mr.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            mr.setAudioChannels(1)
            mr.setAudioSamplingRate(16_000)
            mr.setAudioEncodingBitRate(32_000)
            mr.setMaxDuration(MAX_RECORDING_SECONDS * 1000)
            mr.setOutputFile(file.absolutePath)
            mr.setOnInfoListener { _, what, _ ->
                if (what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_DURATION_REACHED) finish()
            }
            mr.prepare()
            mr.start()
        } catch (e: Exception) {
            // 마이크를 다른 앱이 쓰고 있거나 권한이 없으면 여기로 온다
            Log.w(TAG, "녹음을 시작하지 못했습니다", e)
            mr.release()
            file.delete()
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return
        }
        recorder = mr
        current = ActiveRecording(meetingId, SystemClock.elapsedRealtime()).also(RecordingState::set)
    }

    private fun finish() {
        val mr = recorder
        val active = current
        recorder = null
        current = null
        RecordingState.set(null)
        if (mr != null && active != null) {
            val seconds = ((SystemClock.elapsedRealtime() - active.startedAtMillis) / 1000).toInt().coerceIn(1, MAX_RECORDING_SECONDS)
            val stopped = try {
                mr.stop()
                true
            } catch (e: RuntimeException) {
                // 시작 직후 바로 멈추면 녹음된 내용이 없어 여기로 온다
                Log.w(TAG, "녹음을 마무리하지 못했습니다", e)
                false
            } finally {
                mr.release()
            }
            val file = recordingFile(this, active.meetingId)
            if (stopped && file.length() > 0) WorkManagerRecordingUploads.enqueue(this, active.meetingId, seconds) else file.delete()
        }
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        // 앱이 강제로 끝나는 등 멈추기 전에 서비스가 사라지면, 녹음한 데까지 저장해 올린다
        if (recorder != null) finish()
        super.onDestroy()
    }

    private fun notification(): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager?.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "회의 녹음", NotificationManager.IMPORTANCE_LOW).apply {
                description = "회의를 녹음하는 동안 떠 있습니다"
            },
        )
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, RecordingService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("회의 녹음 중")
            .setContentText("녹음을 멈추면 요약을 만듭니다")
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "녹음 멈추기", stop).build())
            .build()
    }
}
