package dev.namecard.app.shared.ui

import android.app.Activity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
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
import dev.namecard.app.shared.findActivity

// 표현 계층(공통): [명함 촬영]·[사진에서 고르기] 버튼과 "읽는 중", 실패, [다시 시도] 표시.
// [명함 추가] 화면과 [내 명함] 화면이 함께 쓴다. 읽은 결과를 어느 칸에 넣을지는 각 화면이 정한다.
// 촬영은 구글 문서 스캐너(구글 플레이 서비스)를 쓴다. 명함 테두리를 찾아 잘라 주므로 배경이 빠져 인식이 정확해지고
// (실측: 잘리지 않은 사진에서 이메일의 점을 놓침) 사진이 작아진다. 스캐너 화면은 구글 플레이 서비스가 띄우므로
// 이 앱은 카메라 권한을 받지 않는다. 스캐너를 쓸 수 없는 폰에서는 사진 선택기(권한 필요 없음)로 고르게 한다.

/** [명함 촬영]과 [사진에서 고르기]를 여는 함수 둘. rememberCardScanLaunchers로 만든다. */
class CardScanLaunchers(val startScanner: () -> Unit, val pickPhoto: () -> Unit)

/**
 * 스캐너와 사진 선택기 실행기를 등록한다. onImage: 찍거나 고른 사진의 주소(문자열).
 * 목록(LazyColumn) 안의 한 줄처럼 스크롤로 사라질 수 있는 곳에 촬영 칸을 둘 때는, 이 함수를 화면 맨 위에서 불러 넘긴다.
 * 촬영 칸이 사라져도 실행기가 살아 있어, 스캐너를 준비하는 사이 스크롤해도 촬영 화면이 열린다.
 */
@Composable
fun rememberCardScanLaunchers(onImage: (String) -> Unit): CardScanLaunchers {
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
    // 그때 launch를 부르면 앱이 멈춘다. 실행기를 등록한 곳이 살아 있을 때만 실행한다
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
    return CardScanLaunchers(startScanner, pickPhoto)
}

/**
 * hint: 버튼 위 안내 글. enabled: 버튼을 누를 수 있는지(저장 중 등에는 막는다).
 * error: 실패 안내(없으면 null). canRetry: 같은 사진을 다시 보내 볼 만한 실패인지.
 * onImage: 찍거나 고른 사진의 주소(문자열). 실행기를 이 칸 안에서 등록한다.
 */
@Composable
fun CardScanPanel(
    hint: String,
    scanning: Boolean,
    enabled: Boolean,
    error: String?,
    canRetry: Boolean,
    onImage: (String) -> Unit,
    onRetry: () -> Unit,
) = CardScanPanel(hint, scanning, enabled, error, canRetry, rememberCardScanLaunchers(onImage), onRetry)

/** 실행기를 화면 쪽에서 만들어 넘기는 판. */
@Composable
fun CardScanPanel(
    hint: String,
    scanning: Boolean,
    enabled: Boolean,
    error: String?,
    canRetry: Boolean,
    launchers: CardScanLaunchers,
    onRetry: () -> Unit,
) {
    Card {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (scanning) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    CircularProgressIndicator(Modifier.size(24.dp))
                    Text("명함을 읽는 중입니다…")
                }
            } else {
                Text(hint)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = launchers.startScanner, enabled = enabled) { Text("명함 촬영") }
                    OutlinedButton(onClick = launchers.pickPhoto, enabled = enabled) { Text("사진에서 고르기") }
                }
            }
            error?.let { message ->
                Text(message, color = MaterialTheme.colorScheme.error)
                if (canRetry) {
                    OutlinedButton(onClick = onRetry, enabled = enabled) { Text("다시 시도") }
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
