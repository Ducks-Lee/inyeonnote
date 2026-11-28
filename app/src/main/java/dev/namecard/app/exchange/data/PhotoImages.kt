package dev.namecard.app.exchange.data

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.exchange.domain.PHOTO_QUALITIES
import dev.namecard.app.exchange.domain.PHOTO_TARGET_BYTES
import dev.namecard.app.exchange.domain.finalEdge
import dev.namecard.app.exchange.domain.sampleSizeFor
import dev.namecard.app.exchange.domain.squareCrop
import java.io.ByteArrayOutputStream

// 데이터 계층: 사진 고르기 창(Photo Picker)에서 고른 그림을 읽어, 바로 세우고 가운데 정사각형으로 잘라 512px 이하 JPEG로 만든다.
// 사진 고르기 창은 고른 그림 하나만 앱에 넘겨 주므로 저장소 권한이 필요 없다. 오래 걸릴 수 있어 화면 스레드가 아닌 곳에서 부른다.

fun squarePhotoJpeg(context: Context, uri: Uri): ByteArray {
    val resolver = context.contentResolver
    try {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        resolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, bounds) }
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) throw ExchangeError.Invalid("사진을 읽을 수 없습니다")
        val options = BitmapFactory.Options().apply { inSampleSize = sampleSizeFor(bounds.outWidth, bounds.outHeight) }
        val decoded = resolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, options) }
            ?: throw ExchangeError.Invalid("사진을 읽을 수 없습니다")
        val orientation = resolver.openInputStream(uri)?.use {
            ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)
        } ?: ExifInterface.ORIENTATION_NORMAL
        val upright = rotated(decoded, orientation)
        val crop = squareCrop(upright.width, upright.height)
        val edge = finalEdge(crop.size)
        val matrix = Matrix().apply { postScale(edge.toFloat() / crop.size, edge.toFloat() / crop.size) }
        val square = Bitmap.createBitmap(upright, crop.left, crop.top, crop.size, crop.size, matrix, true)
        return compressed(square)
    } catch (e: ExchangeError) {
        throw e
    } catch (e: SecurityException) {
        throw ExchangeError.Invalid("사진을 열 수 없습니다")
    } catch (e: java.io.IOException) {
        throw ExchangeError.Invalid("사진을 읽을 수 없습니다")
    } catch (e: OutOfMemoryError) {
        throw ExchangeError.Invalid("사진이 너무 큽니다")
    }
}

private fun rotated(bitmap: Bitmap, orientation: Int): Bitmap {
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

/** 품질을 낮춰 가며 목표 크기 안에 드는 첫 JPEG. 모두 넘으면 가장 작은 것. 새로 만든 JPEG라 원본의 위치 정보 등은 없다. */
private fun compressed(source: Bitmap): ByteArray {
    // JPEG에는 투명도가 없어 투명한 부분이 검게 된다. 투명한 로고는 흰 바탕 위에 그린 뒤 압축한다
    val bitmap = if (source.hasAlpha()) {
        Bitmap.createBitmap(source.width, source.height, Bitmap.Config.ARGB_8888).also {
            val canvas = Canvas(it)
            canvas.drawColor(Color.WHITE)
            canvas.drawBitmap(source, 0f, 0f, null)
        }
    } else {
        source
    }
    var last = ByteArray(0)
    for (quality in PHOTO_QUALITIES) {
        val out = ByteArrayOutputStream()
        bitmap.compress(Bitmap.CompressFormat.JPEG, quality, out)
        last = out.toByteArray()
        if (last.size <= PHOTO_TARGET_BYTES) break
    }
    return last
}
