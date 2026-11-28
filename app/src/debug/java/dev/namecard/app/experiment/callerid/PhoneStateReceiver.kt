package dev.namecard.app.experiment.callerid

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.telephony.TelephonyManager

// 실험: 통화 상태 방송 수신(외부 연동). 앱 화면이 닫혀 있을 때도 통화가 끝난 시점을 받는지 기록한다.
// 상대 번호는 통화 기록 권한이 있어야 실리므로 여기서는 상태만 본다.

class PhoneStateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != TelephonyManager.ACTION_PHONE_STATE_CHANGED) return
        val state = when (intent.getStringExtra(TelephonyManager.EXTRA_STATE)) {
            TelephonyManager.EXTRA_STATE_RINGING -> "울림"
            TelephonyManager.EXTRA_STATE_OFFHOOK -> "통화 중"
            TelephonyManager.EXTRA_STATE_IDLE -> "대기" // 앞선 울림·통화 중 기록과 이어 보면 통화 끝이다
            else -> "모름"
        }
        val screen = if (CallerIdExperimentActivity.visible) "실험 화면 보임" else "실험 화면 안 보임"
        CallExperimentLog.add(context, "통화 상태 방송", "$state, $screen")
    }
}
