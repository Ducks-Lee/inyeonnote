package dev.namecard.app.shared.ui

import android.content.ActivityNotFoundException
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import dev.namecard.app.shared.newPhotoCaptureUri

// 표현 계층(공통): 사진을 얻는 두 길. 기본은 폰 카메라로 바로 찍기, 보조로 앨범에서 고르기.
// 카메라는 폰의 카메라 앱을 잠깐 띄웠다가 찍은 사진을 돌려받는다(이 앱은 카메라 권한이 필요 없다).
class PhotoSource internal constructor(val take: () -> Unit, val pick: () -> Unit)

@Composable
fun rememberPhotoSource(onPhoto: (Uri) -> Unit): PhotoSource {
    val context = LocalContext.current
    // 카메라 앱이 떠 있는 동안 이 화면이 다시 만들어져도 받을 파일 주소를 잃지 않게 저장한다
    var pending by rememberSaveable { mutableStateOf<String?>(null) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri -> if (uri != null) onPhoto(uri) }
    val camera = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { saved ->
        val uri = pending
        pending = null
        if (saved && uri != null) onPhoto(Uri.parse(uri))
    }
    val pick = { picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }
    val take = {
        val uri = newPhotoCaptureUri(context)
        pending = uri.toString()
        try {
            camera.launch(uri)
        } catch (e: ActivityNotFoundException) {
            // 카메라 앱이 없는 폰이면 앨범에서 고르게 한다
            pending = null
            pick()
        }
    }
    return PhotoSource(take, pick)
}

/** [사진 찍기]/[다시 찍기]와 [앨범에서 고르기] 버튼 한 줄. */
@Composable
fun PhotoSourceButtons(source: PhotoSource, hasPhoto: Boolean, enabled: Boolean = true) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = source.take, enabled = enabled) { Text(if (hasPhoto) "다시 찍기" else "사진 찍기") }
        TextButton(onClick = source.pick, enabled = enabled) { Text("앨범에서 고르기") }
    }
}
