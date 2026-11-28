package dev.namecard.app.calendar.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import dev.namecard.app.calendar.data.DeviceCalendar
import dev.namecard.app.calendar.data.WritableCalendar
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.ZoneId

// 화면 계층: 0단계 실험용. 기기 캘린더에 시험 일정을 써 보고 구글캘린더에 보이는지 확인한다.

private val CALENDAR_PERMISSIONS = arrayOf(Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR)

@Composable
fun CalendarExperimentScreen(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val calendar = remember { DeviceCalendar(context.contentResolver) }
    val scope = rememberCoroutineScope()

    fun hasPermissions() = CALENDAR_PERMISSIONS.all {
        context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED
    }

    var granted by remember { mutableStateOf(hasPermissions()) }
    var calendars by remember { mutableStateOf<List<WritableCalendar>>(emptyList()) }
    var message by rememberSaveable { mutableStateOf("") }
    // 화면을 돌려도 남도록 저장한다. 실제 회의 기록에서는 일정 번호를 저장소에 둔다.
    var lastEventId by rememberSaveable { mutableStateOf<Long?>(null) }
    var busy by remember { mutableStateOf(false) }

    fun loadCalendars() = scope.launch {
        withContext(Dispatchers.IO) { calendar.writableCalendars() }
            .onSuccess { calendars = it; message = "쓸 수 있는 캘린더 ${it.size}개" }
            .onFailure { message = "캘린더 목록을 읽지 못했습니다: ${it.message}" }
    }

    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        // 결과 맵 대신 실제 권한 상태를 다시 확인한다(요청을 취소하면 빈 결과가 올 수 있음)
        granted = hasPermissions()
        if (granted) loadCalendars() else message = "캘린더 권한이 거부되었습니다."
    }

    Column(modifier = modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("캘린더 쓰기 실험", style = MaterialTheme.typography.titleLarge)
        if (!granted) {
            Button(onClick = { launcher.launch(CALENDAR_PERMISSIONS) }) { Text("캘린더 권한 요청") }
        } else {
            OutlinedButton(onClick = { loadCalendars() }) { Text("캘린더 목록 불러오기") }
        }
        if (message.isNotEmpty()) Text(message)
        lastEventId?.let { id ->
            OutlinedButton(enabled = !busy, onClick = {
                busy = true
                scope.launch {
                    val result = withContext(Dispatchers.IO) { calendar.deleteEvent(id) }
                    message = result.fold(
                        { n -> if (n > 0) "시험 일정($id)을 지웠습니다." else "시험 일정을 찾지 못했습니다." },
                        { e -> "시험 일정을 지우지 못했습니다: ${e.message}" },
                    )
                    if (result.isSuccess && lastEventId == id) lastEventId = null
                    busy = false
                }
            }) { Text("방금 쓴 시험 일정 지우기") }
        }
        Text("캘린더를 누르면 1시간 뒤 30분짜리 시험 일정을 씁니다.", style = MaterialTheme.typography.bodySmall)
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(calendars, key = { it.id }) { cal ->
                Card(
                    modifier = Modifier.fillMaxWidth().clickable(enabled = !busy) {
                        busy = true
                        scope.launch {
                            val start = System.currentTimeMillis() + 60 * 60 * 1000
                            val end = start + 30 * 60 * 1000
                            val id = withContext(Dispatchers.IO) {
                                calendar.insertEvent(cal.id, "[실험] 명함 앱 캘린더 쓰기", start, end, ZoneId.systemDefault().id)
                            }
                            id.onSuccess {
                                lastEventId = it
                                message = "「${cal.displayName}」에 일정 번호 $it 로 썼습니다."
                            }.onFailure { message = "일정을 쓰지 못했습니다: ${it.message}" }
                            busy = false
                        }
                    },
                ) {
                    Column(Modifier.padding(12.dp)) {
                        Text(cal.displayName, style = MaterialTheme.typography.titleMedium)
                        Text("계정: ${cal.accountName}")
                        Text("종류: ${cal.accountType}  동기화: ${if (cal.syncEvents) "켜짐" else "꺼짐"}")
                    }
                }
            }
        }
    }
}
