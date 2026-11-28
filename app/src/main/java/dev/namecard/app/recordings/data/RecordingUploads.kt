package dev.namecard.app.recordings.data

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import dev.namecard.app.NamecardApplication
import dev.namecard.app.recordings.domain.RecordingError
import dev.namecard.app.recordings.domain.RecordingUploads
import dev.namecard.app.recordings.domain.UploadState
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

// 데이터 계층: 녹음 파일 올리기. 예약 작업(WorkManager)이라 앱을 닫아도 인터넷이 될 때 이어서 올린다.
// 올리면 폰의 녹음 파일을 지운다. 다시 보내도 같은 결과인 거절(파일이 너무 큼, 한도 초과 등)은 다시 시도하지 않고
// 파일을 남겨 둔다. 사용자가 [다시 올리기]나 [녹음 버리기]를 고른다.

private const val KEY_MEETING = "meeting_id"
private const val KEY_SECONDS = "duration_seconds"
private const val KEY_UPLOAD = "upload_key"
private const val KEY_MESSAGE = "message"
private const val KEY_CAN_RETRY = "can_retry"
private const val SECONDS_PREFS = "recording_uploads"

private fun workName(meetingId: String) = "recording-upload-$meetingId"

class WorkManagerRecordingUploads(private val context: Context) : RecordingUploads {

    override fun state(meetingId: String): Flow<UploadState> =
        WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(workName(meetingId)).map { infos ->
            val info = infos.lastOrNull() ?: return@map pendingFileState(meetingId)
            when (info.state) {
                WorkInfo.State.ENQUEUED, WorkInfo.State.RUNNING, WorkInfo.State.BLOCKED -> UploadState.Uploading
                WorkInfo.State.SUCCEEDED -> UploadState.Done
                // [녹음 버리기]로 파일을 지웠으면 끝난 작업 기록이 남아 있어도 보여 줄 것이 없다
                WorkInfo.State.FAILED -> if (!recordingFile(context, meetingId).exists()) UploadState.Idle else UploadState.Failed(
                    info.outputData.getString(KEY_MESSAGE) ?: "녹음을 올리지 못했습니다",
                    canRetry = info.outputData.getBoolean(KEY_CAN_RETRY, true),
                )
                WorkInfo.State.CANCELLED -> pendingFileState(meetingId)
            }
        }

    /**
     * 올리기 기록이 없는데 파일이 남아 있을 때. 녹음 길이가 저장돼 있으면(작업 기록이 정리된 뒤 등) 다시 올릴 수 있다.
     * 길이가 없으면 녹음 중에 앱이 강제로 끝나 파일이 마무리되지 않은 것이라 버리기만 할 수 있다.
     */
    private fun pendingFileState(meetingId: String): UploadState = when {
        !recordingFile(context, meetingId).exists() -> UploadState.Idle
        prefs(context).getInt(meetingId, 0) > 0 -> UploadState.Failed("올리지 못한 녹음이 있습니다", canRetry = true)
        else -> UploadState.Failed("녹음 중에 앱이 꺼져 녹음이 끝까지 저장되지 않았습니다", canRetry = false)
    }

    override fun retry(meetingId: String) {
        val p = prefs(context)
        val seconds = p.getInt(meetingId, 0)
        val key = p.getString(uploadKeyName(meetingId), null)
        if (seconds > 0 && key != null && recordingFile(context, meetingId).exists()) schedule(context, meetingId, seconds, key)
    }

    override fun discard(meetingId: String) {
        WorkManager.getInstance(context).cancelUniqueWork(workName(meetingId))
        forget(context, meetingId)
    }

    companion object {
        /** 녹음을 멈춘 직후 부른다. 이 녹음의 번호를 새로 만든다. */
        fun enqueue(context: Context, meetingId: String, durationSeconds: Int) {
            // 다시 올리기에 쓸 녹음 길이와 번호를 폰에 남긴다(파일과 함께 지운다)
            val key = java.util.UUID.randomUUID().toString()
            prefs(context).edit().putInt(meetingId, durationSeconds).putString(uploadKeyName(meetingId), key).apply()
            schedule(context, meetingId, durationSeconds, key)
        }

        private fun schedule(context: Context, meetingId: String, durationSeconds: Int, uploadKey: String) {
            val request = OneTimeWorkRequestBuilder<RecordingUploadWorker>()
                .setInputData(workDataOf(KEY_MEETING to meetingId, KEY_SECONDS to durationSeconds, KEY_UPLOAD to uploadKey))
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(workName(meetingId), ExistingWorkPolicy.REPLACE, request)
        }
    }
}

private fun prefs(context: Context) = context.getSharedPreferences(SECONDS_PREFS, Context.MODE_PRIVATE)

private fun uploadKeyName(meetingId: String) = "$meetingId.upload_key"

/** 폰의 녹음 파일과 녹음 길이, 번호를 지운다. */
private fun forget(context: Context, meetingId: String) {
    recordingFile(context, meetingId).delete()
    prefs(context).edit().remove(meetingId).remove(uploadKeyName(meetingId)).apply()
}

class RecordingUploadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as NamecardApplication
        val meetingId = inputData.getString(KEY_MEETING) ?: return Result.failure()
        val seconds = inputData.getInt(KEY_SECONDS, 0)
        val uploadKey = inputData.getString(KEY_UPLOAD)
        val file = recordingFile(applicationContext, meetingId)
        if (!file.exists() || seconds <= 0 || uploadKey == null) return fail("올릴 녹음 파일이 없습니다", canRetry = false)
        return try {
            app.recordingRepository.upload(meetingId, file, seconds, uploadKey)
            forget(applicationContext, meetingId)
            Result.success()
        } catch (_: RecordingError.Network) {
            Result.retry()
        } catch (e: RecordingError.Server) {
            // 서버 쪽 일시 오류(5xx)는 다시 시도한다. 로그인이 풀린 경우(401) 등은 사용자가 다시 올린다
            if (e.status >= 500) Result.retry() else fail(e.message ?: "녹음을 올리지 못했습니다", canRetry = true)
        } catch (e: RecordingError.NotFound) {
            // 그사이 회의를 지웠다. 녹음도 필요 없다
            forget(applicationContext, meetingId)
            fail(e.message ?: "회의를 찾을 수 없습니다", canRetry = false)
        } catch (e: RecordingError) {
            // 한도 초과, 처리 중, 꺼짐, 파일 거절: 파일은 남겨 두고 사용자에게 맡긴다
            fail(e.message ?: "녹음을 올리지 못했습니다", canRetry = e !is RecordingError.Rejected)
        }
    }

    private fun fail(message: String, canRetry: Boolean) =
        Result.failure(workDataOf(KEY_MESSAGE to message, KEY_CAN_RETRY to canRetry))
}
