package dev.namecard.app.shared

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent

// 화면 계층 공통: 글을 다른 앱(메신저, 노트, 메일 등)으로 보내는 공유 창 열기.

/** 공유 창을 연다. 열 수 없으면 false. title은 공유 창 위쪽에 보이는 말이다. */
fun shareText(context: Context, text: String, title: String): Boolean {
    val send = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_TEXT, text)
    }
    return try {
        context.startActivity(Intent.createChooser(send, title))
        true
    } catch (e: ActivityNotFoundException) {
        false
    }
}
