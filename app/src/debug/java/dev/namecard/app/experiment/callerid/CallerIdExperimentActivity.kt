package dev.namecard.app.experiment.callerid

import android.Manifest
import android.app.role.RoleManager
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.telephony.TelephonyCallback
import android.telephony.TelephonyManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

// 실험 화면(표현 계층). 0단계 실험: 발신자 표시 역할로 통화 순간 상대 번호를 받는지, 통화 종료를 잡는지 확인한다.
// 디버그 빌드에만 들어간다. 통화를 막거나 번호 전체를 저장하지 않는다.

class CallerIdExperimentActivity : ComponentActivity() {
    private var telephonyCallback: TelephonyCallback? = null
    private var refreshTick by mutableIntStateOf(0)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MaterialTheme { ExperimentScreen() } }
        registerCallStateCallback()
    }

    override fun onResume() {
        super.onResume()
        visible = true
        refreshTick++ // 다른 앱에서 돌아오면 역할·권한·기록을 다시 읽는다
    }

    override fun onPause() {
        visible = false
        super.onPause()
    }

    override fun onDestroy() {
        unregisterCallStateCallback()
        super.onDestroy()
    }

    /** 이 화면이 살아 있는 동안 통화 상태 콜백을 받는다(API 31 이상, 전화 상태 권한 필요). 화면이 뒤로 가도 받는지 기록한다. */
    private fun registerCallStateCallback() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || telephonyCallback != null) return
        if (!granted(Manifest.permission.READ_PHONE_STATE)) return
        val callback = object : TelephonyCallback(), TelephonyCallback.CallStateListener {
            // 등록하는 순간 현재 상태가 한 번 온다. 그것을 통화 끝으로 오해하지 않게 첫 알림은 따로 적고,
            // "대기"는 그 전에 울림이나 통화 중을 본 뒤에만 통화 끝으로 적는다
            private var first = true
            private var sawCall = false

            override fun onCallStateChanged(state: Int) {
                val name = when (state) {
                    TelephonyManager.CALL_STATE_RINGING -> "울림"
                    TelephonyManager.CALL_STATE_OFFHOOK -> "통화 중"
                    TelephonyManager.CALL_STATE_IDLE -> if (sawCall) "대기(통화 끝)" else "대기"
                    else -> "모름($state)"
                }.let { if (first) "처음 상태: $it" else it }
                first = false
                sawCall = state != TelephonyManager.CALL_STATE_IDLE
                val screen = if (visible) "실험 화면 보임" else "실험 화면 안 보임"
                CallExperimentLog.add(this@CallerIdExperimentActivity, "통화 상태 콜백", "$name, $screen")
                refreshTick++
            }
        }
        getSystemService(TelephonyManager::class.java).registerTelephonyCallback(mainExecutor, callback)
        telephonyCallback = callback
    }

    private fun unregisterCallStateCallback() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return
        telephonyCallback?.let { getSystemService(TelephonyManager::class.java).unregisterTelephonyCallback(it) }
        telephonyCallback = null
    }

    private fun granted(permission: String) = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun roleStatus(): String {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return "이 폰은 안드로이드 10 미만이라 역할 기능이 없습니다"
        val roles = getSystemService(RoleManager::class.java)
        return when {
            !roles.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING) -> "이 폰에서는 발신자 표시 역할을 쓸 수 없습니다"
            roles.isRoleHeld(RoleManager.ROLE_CALL_SCREENING) -> "이 앱이 발신자 표시 앱입니다"
            else -> "이 앱은 발신자 표시 앱이 아닙니다"
        }
    }

    @Composable
    private fun ExperimentScreen() {
        val tick = refreshTick
        val lines = remember(tick) { CallExperimentLog.read(this) }
        var lastResult by remember { mutableStateOf<String?>(null) }

        val roleLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            lastResult = if (result.resultCode == RESULT_OK) "역할 요청: 허락됨" else "역할 요청: 허락하지 않음"
            CallExperimentLog.add(this, "역할 요청", lastResult.orEmpty())
            refreshTick++
        }
        val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
            if (ok) registerCallStateCallback()
            refreshTick++
        }

        Scaffold { padding ->
            Column(
                Modifier.padding(padding).padding(16.dp).fillMaxSize(),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text("발신자 표시 역할 실험", style = MaterialTheme.typography.titleLarge)
                Text("역할: ${remember(tick) { roleStatus() }}")
                lastResult?.let { Text(it) }
                Text("전화 상태 권한: ${if (remember(tick) { granted(Manifest.permission.READ_PHONE_STATE) }) "있음" else "없음"}")
                Text("연락처 권한: ${if (remember(tick) { granted(Manifest.permission.READ_CONTACTS) }) "있음" else "없음"}")
                Button(
                    onClick = {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                            val roles = getSystemService(RoleManager::class.java)
                            roleLauncher.launch(roles.createRequestRoleIntent(RoleManager.ROLE_CALL_SCREENING))
                        }
                    },
                    enabled = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q,
                ) { Text("발신자 표시 앱으로 지정 요청") }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { permissionLauncher.launch(Manifest.permission.READ_PHONE_STATE) }) {
                        Text("전화 상태 권한")
                    }
                    OutlinedButton(onClick = { permissionLauncher.launch(Manifest.permission.READ_CONTACTS) }) {
                        Text("연락처 권한")
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { refreshTick++ }) { Text("기록 새로고침") }
                    OutlinedButton(onClick = { CallExperimentLog.clear(this@CallerIdExperimentActivity); refreshTick++ }) {
                        Text("기록 지우기")
                    }
                }
                HorizontalDivider()
                Text("기록 (최신이 위, 번호는 끝 네 자리만)", style = MaterialTheme.typography.labelMedium)
                if (lines.isEmpty()) Text("기록이 없습니다.")
                LazyColumn(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    items(lines) { Text(it, style = MaterialTheme.typography.bodySmall) }
                }
            }
        }
    }

    companion object {
        /** 실험 화면이 지금 보이는지. 방송·콜백이 화면 없이도 오는지 기록하는 데 쓴다. */
        @Volatile var visible: Boolean = false
    }
}
