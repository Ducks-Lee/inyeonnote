package dev.namecard.app.cards.ui

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.google.mlkit.vision.documentscanner.GmsDocumentScannerOptions
import com.google.mlkit.vision.documentscanner.GmsDocumentScanning
import com.google.mlkit.vision.documentscanner.GmsDocumentScanningResult

// 화면 계층: 명함 촬영 버튼과 인식 상태 안내.
// 촬영은 구글 문서 스캐너(구글 플레이 서비스)를 쓴다. 명함 테두리를 찾아 잘라 주므로 배경이 빠져 인식이 정확해지고
// (실측: 잘리지 않은 사진에서 이메일의 점을 놓침) 사진이 작아진다. 스캐너 화면은 구글 플레이 서비스가 띄우므로
// 이 앱은 카메라 권한을 받지 않는다. 스캐너를 쓸 수 없는 폰에서는 사진 선택기(권한 필요 없음)로 고르게 한다.

@Composable
internal fun CardScanSection(state: CardEditState, onImage: (String) -> Unit, onRetry: () -> Unit) {
    val context = LocalContext.current
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        uri?.let { onImage(it.toString()) }
    }
    val scanner = rememberLauncherForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            GmsDocumentScanningResult.fromActivityResultIntent(result.data)?.pages?.firstOrNull()?.imageUri?.let {
                onImage(it.toString())
            }
        }
    }
    // 스캐너 준비(구글 플레이 서비스)는 비동기다. 그사이 사용자가 화면을 떠나면 실행기 등록이 풀려,
    // 그때 launch를 부르면 앱이 멈춘다. 화면이 살아 있을 때만 실행한다
    var active by remember { mutableStateOf(true) }
    DisposableEffect(Unit) {
        active = true
        onDispose { active = false }
    }
    val pickPhoto = {
        if (active) picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }
    val startScanner: () -> Unit = {
        val activity = context.findActivity()
        if (activity == null) {
            pickPhoto()
        } else {
            GmsDocumentScanning.getClient(SCANNER_OPTIONS).getStartScanIntent(activity)
                .addOnSuccessListener { sender ->
                    if (active) scanner.launch(IntentSenderRequest.Builder(sender).build())
                }
                .addOnFailureListener { pickPhoto() } // 구글 플레이 서비스가 없거나 스캐너를 받을 수 없는 폰
        }
    }

    Card {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (state.scanning) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    CircularProgressIndicator(Modifier.size(24.dp))
                    Text("명함을 읽는 중입니다…")
                }
            } else {
                Text("명함을 찍으면 칸을 채워 드립니다. 펜으로 적은 글씨는 손글씨 메모로 들어갑니다.")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = startScanner, enabled = state.editable) { Text("명함 촬영") }
                    OutlinedButton(onClick = pickPhoto, enabled = state.editable) { Text("사진에서 고르기") }
                }
            }
            state.scanError?.let { error ->
                Text(error, color = MaterialTheme.colorScheme.error)
                if (state.canRetryScan) {
                    OutlinedButton(onClick = onRetry, enabled = state.editable) { Text("다시 시도") }
                }
            }
        }
    }
}

// 명함 한 장만, JPEG로. 갤러리에서 가져오기도 허용(스캐너 화면 안에서 사진을 골라도 테두리 자르기를 한다)
private val SCANNER_OPTIONS: GmsDocumentScannerOptions = GmsDocumentScannerOptions.Builder()
    .setGalleryImportAllowed(true)
    .setPageLimit(1)
    .setResultFormats(GmsDocumentScannerOptions.RESULT_FORMAT_JPEG)
    .setScannerMode(GmsDocumentScannerOptions.SCANNER_MODE_BASE)
    .build()

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}
