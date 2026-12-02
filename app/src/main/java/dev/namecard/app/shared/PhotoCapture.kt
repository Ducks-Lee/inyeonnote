package dev.namecard.app.shared

import android.content.Context
import android.net.Uri
import androidx.core.content.FileProvider
import java.io.File

// 인프라(공통): 폰 카메라 앱으로 찍은 사진을 받을 임시 파일. 카메라 앱이 이 파일 하나에만 쓸 수 있게 주소를 빌려준다.
// 카메라 앱에 맡기므로 이 앱은 카메라 권한이 필요 없다. 앱 임시 폴더(cache/captures)에 두고, 찍을 때마다 같은 파일을 덮어쓴다.
class PhotoCaptureProvider : FileProvider()

fun newPhotoCaptureUri(context: Context): Uri {
    val dir = File(context.cacheDir, "captures").apply { mkdirs() }
    val file = File(dir, "photo.jpg").apply { delete() }
    // AndroidManifest의 PhotoCaptureProvider authority와 같아야 한다
    return FileProvider.getUriForFile(context, "${context.packageName}.captures", file)
}
