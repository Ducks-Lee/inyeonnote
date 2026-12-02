package dev.namecard.app.recordings.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.SystemClock
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import dev.namecard.app.shared.ui.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.namecard.app.recordings.domain.RecordingStatus
import dev.namecard.app.recordings.domain.UploadState
import dev.namecard.app.recordings.domain.elapsedText
import dev.namecard.app.recordings.domain.statusText
import dev.namecard.app.recordings.domain.summaryLines
import kotlinx.coroutines.delay

// 표현 계층: 회의 화면 안의 녹음 칸. [녹음] 시작·멈춤, 올리기와 처리 상태, 요약과 전체 글, [요약을 회의 내용에 넣기].

@Composable
fun RecordingSection(viewModel: RecordingViewModel, currentSummary: String, setSummary: (String) -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var showTranscript by rememberSaveable { mutableStateOf(false) }
    var confirmDelete by rememberSaveable { mutableStateOf(false) }
    var micDenied by rememberSaveable { mutableStateOf(false) }

    // 녹음 알림을 보이려면 안드로이드 13부터 알림 허락이 필요하다. 허락하지 않아도 녹음은 된다
    val notifyLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }

    // 권한 요청 창은 한 번에 하나만 뜬다. 마이크를 먼저 묻고, 녹음을 시작한 뒤 알림을 묻는다
    fun startWithNotificationAsk() {
        viewModel.start()
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    val micLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        micDenied = !granted
        if (granted) startWithNotificationAsk()
    }

    fun startRecording() {
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            startWithNotificationAsk()
        } else {
            micLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
        Text("회의 녹음 요약", style = MaterialTheme.typography.titleMedium)
        when {
            state.recordingHere -> {
                var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
                LaunchedEffect(state.startedAtMillis) {
                    while (true) {
                        now = SystemClock.elapsedRealtime()
                        delay(1_000)
                    }
                }
                val seconds = ((now - (state.startedAtMillis ?: now)) / 1000).coerceAtLeast(0)
                Text("녹음 중 ${elapsedText(seconds)} (최대 3시간). 화면을 꺼도 녹음은 이어집니다.")
                Button(onClick = viewModel::stop, modifier = Modifier.fillMaxWidth()) { Text("녹음 멈추고 요약 만들기") }
            }
            state.recordingElsewhere -> Text("다른 회의를 녹음하는 중입니다. 그 녹음을 멈춘 뒤 시작할 수 있습니다.")
            else -> {
                val label = if (state.recording != null) "다시 녹음하기(지금 요약은 바뀝니다)" else "녹음 시작"
                OutlinedButton(onClick = ::startRecording, enabled = state.canStart, modifier = Modifier.fillMaxWidth()) { Text(label) }
            }
        }
        if (micDenied) Text("마이크를 허락해야 녹음할 수 있습니다. 폰 설정에서 이 앱의 마이크를 허락해 주세요.", color = MaterialTheme.colorScheme.error)

        when (val upload = state.upload) {
            UploadState.Uploading -> Text("녹음을 올리는 중입니다. 앱을 닫아도 이어서 올립니다.")
            is UploadState.Failed -> {
                Text(upload.message, color = MaterialTheme.colorScheme.error)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (upload.canRetry) OutlinedButton(onClick = viewModel::retryUpload) { Text("다시 올리기") }
                    TextButton(onClick = viewModel::discardUpload) { Text("녹음 버리기") }
                }
            }
            else -> Unit
        }

        val r = state.recording
        if (r != null && state.upload !is UploadState.Uploading) {
            Text(statusText(r.status) + if (r.durationSeconds > 0) " (녹음 ${elapsedText(r.durationSeconds.toLong())})" else "")
            if (r.status == RecordingStatus.FAILED && r.error.isNotBlank()) Text(r.error, color = MaterialTheme.colorScheme.error)
            if (r.canRetrySummary) OutlinedButton(onClick = viewModel::retrySummary, enabled = !state.busy) { Text("요약 다시 하기") }
            if (r.summary.isNotBlank()) {
                // 빈 줄은 건너뛰고, 제목은 크게 굵게 그려 단락을 나눈다
                summaryLines(r.summary).filter { it.text.isNotBlank() }.forEach { line ->
                    if (line.heading) {
                        Text(
                            line.text,
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(top = 8.dp),
                        )
                    } else {
                        Text(line.text, style = MaterialTheme.typography.bodyMedium)
                    }
                }
                Button(onClick = { viewModel.insertInto(currentSummary, setSummary) }, modifier = Modifier.fillMaxWidth()) {
                    Text("요약을 회의 내용에 넣기")
                }
            }
            if (r.transcript.isNotBlank()) {
                TextButton(onClick = { showTranscript = !showTranscript }) { Text(if (showTranscript) "전체 글 접기" else "전체 글 보기") }
                if (showTranscript) Text(r.transcript, style = MaterialTheme.typography.bodySmall)
            }
            if (!r.status.inProgress) {
                TextButton(onClick = { confirmDelete = true }, enabled = !state.busy) { Text("녹음 기록 지우기") }
            }
        }
        state.message?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    }

    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("녹음 기록을 지울까요?") },
            text = { Text("전체 글과 요약이 지워집니다. 회의 요약 칸에 넣은 내용은 그대로 남습니다.") },
            confirmButton = { TextButton(onClick = { confirmDelete = false; viewModel.deleteRecording() }) { Text("지우기") } },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("취소") } },
        )
    }
}
