package dev.namecard.app.cards.data

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import dev.namecard.app.cards.domain.SCAN_JPEG_QUALITY
import dev.namecard.app.cards.domain.SCAN_MAX_EDGE
import dev.namecard.app.cards.domain.ScanImageReader
import dev.namecard.app.cards.domain.decodeSampleSize
import dev.namecard.app.cards.domain.scaledSize
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.io.InputStream

// 데이터 계층: 고른 사진(문서 스캐너 결과나 사진 선택기)을 읽어 긴 변 1024 이하 JPEG로 만든다.
// 휴대폰 사진(약 4000×3000, 3MB 안팎)을 그대로 올리지 않아 전송 시간과 서버 처리량을 줄인다.
// 인식 요금도 사진 크기에 비례하는데, 서버도 같은 크기로 줄이므로 요금은 서버가 정한다. 앱은 전송량을 줄이는 쪽이다.

class AndroidScanImageReader(private val context: Context) : ScanImageReader {

    override suspend fun read(uri: String): ByteArray = withContext(Dispatchers.IO) {
        val source = Uri.parse(uri)
        val resolver = context.contentResolver
        // 1) 크기만 먼저 읽는다
        val (width, height) = imageSize({ resolver.openInputStream(source) }) { stream ->
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeStream(stream, null, bounds) // 크기만 읽을 때는 성공해도 null을 돌려준다
            bounds.outWidth to bounds.outHeight
        }
        // 2) 필요한 만큼만 건너뛰며 읽는다(메모리 절약)
        val options = BitmapFactory.Options().apply { inSampleSize = decodeSampleSize(width, height) }
        val decoded = resolver.openInputStream(source)?.use { BitmapFactory.decodeStream(it, null, options) }
            ?: throw IllegalArgumentException("사진을 읽을 수 없습니다")
        // 3) 돌려 찍은 사진은 바로 세운다(사진 정보의 방향 값)
        val orientation = resolver.openInputStream(source)?.use {
            ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)
        } ?: ExifInterface.ORIENTATION_NORMAL
        val upright = rotate(decoded, orientation)
        // 4) 긴 변을 맞추고 JPEG로 압축한다
        val (w, h) = scaledSize(upright.width, upright.height, SCAN_MAX_EDGE)
        val scaled = if (w == upright.width && h == upright.height) upright else Bitmap.createScaledBitmap(upright, w, h, true)
        ByteArrayOutputStream().use { out ->
            scaled.compress(Bitmap.CompressFormat.JPEG, SCAN_JPEG_QUALITY, out)
            if (scaled !== upright) scaled.recycle()
            if (upright !== decoded) upright.recycle()
            decoded.recycle()
            out.toByteArray()
        }
    }

    private fun rotate(bitmap: Bitmap, orientation: Int): Bitmap {
        val matrix = Matrix()
        when (orientation) {
            ExifInterface.ORIENTATION_ROTATE_90 -> matrix.postRotate(90f)
            ExifInterface.ORIENTATION_ROTATE_180 -> matrix.postRotate(180f)
            ExifInterface.ORIENTATION_ROTATE_270 -> matrix.postRotate(270f)
            ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> matrix.postScale(-1f, 1f)
            ExifInterface.ORIENTATION_FLIP_VERTICAL -> matrix.postScale(1f, -1f)
            ExifInterface.ORIENTATION_TRANSPOSE -> { matrix.postRotate(90f); matrix.postScale(-1f, 1f) }
            ExifInterface.ORIENTATION_TRANSVERSE -> { matrix.postRotate(270f); matrix.postScale(-1f, 1f) }
            else -> return bitmap
        }
        return Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, matrix, true)
    }
}

/**
 * 사진의 가로·세로 크기. 스트림을 열지 못하면 "열 수 없음", 크기가 0 이하면 "읽을 수 없음"으로 실패한다.
 * 성공 여부는 크기로만 판단한다. 크기만 읽는 방식(inJustDecodeBounds)은 성공해도 사진 대신 null을 돌려주기 때문이다.
 */
internal fun imageSize(open: () -> InputStream?, measure: (InputStream) -> Pair<Int, Int>): Pair<Int, Int> {
    val stream = open() ?: throw IllegalArgumentException("사진을 열 수 없습니다")
    val (width, height) = stream.use(measure)
    if (width <= 0 || height <= 0) throw IllegalArgumentException("사진을 읽을 수 없습니다")
    return width to height
}
