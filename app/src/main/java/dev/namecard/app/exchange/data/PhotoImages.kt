package dev.namecard.app.exchange.data

import android.content.Context
import android.net.Uri
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.shared.UnreadablePhoto

// 데이터 계층: 내 전자명함 사진을 고른 그림에서 만든다. 줄이는 일은 공용 코드(shared/SquarePhoto.kt)가 하고,
// 읽지 못하면 교환 화면이 다루는 오류(ExchangeError.Invalid)로 바꾼다.

fun squarePhotoJpeg(context: Context, uri: Uri): ByteArray = try {
    dev.namecard.app.shared.squarePhotoJpeg(context, uri)
} catch (e: UnreadablePhoto) {
    throw ExchangeError.Invalid(e.message ?: "사진을 읽을 수 없습니다")
}
