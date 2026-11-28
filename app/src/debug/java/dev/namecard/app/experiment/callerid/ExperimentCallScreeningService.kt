package dev.namecard.app.experiment.callerid

import android.os.Build
import android.telecom.Call
import android.telecom.CallScreeningService

// 실험: 발신자 표시 서비스(외부 연동). 통화를 막지 않고, 시스템이 무엇을 알려 주는지만 기록한다.
// 공식 문서(CallScreeningService): 수신·발신 모두 onScreenCall이 불린다. 폰 연락처에 있는 번호는
// 연락처 읽기 권한이 있어야 전달된다. 수신 통화는 5초 안에 respondToCall로 답해야 하고, 발신에는 답이 무시된다.

class ExperimentCallScreeningService : CallScreeningService() {
    override fun onScreenCall(callDetails: Call.Details) {
        val incoming = Build.VERSION.SDK_INT < Build.VERSION_CODES.Q ||
            callDetails.callDirection == Call.Details.DIRECTION_INCOMING
        // 수신 통화는 기록보다 먼저 허용 응답을 보낸다. 늦으면 벨이 늦게 울린다
        if (incoming) respondToCall(callDetails, CallResponse.Builder().build())

        val direction = when {
            Build.VERSION.SDK_INT < Build.VERSION_CODES.Q -> "수신(방향 확인 불가, API 29 미만)"
            callDetails.callDirection == Call.Details.DIRECTION_INCOMING -> "수신"
            callDetails.callDirection == Call.Details.DIRECTION_OUTGOING -> "발신"
            else -> "방향 모름"
        }
        val number = callDetails.handle?.schemeSpecificPart
        val contactsPermission = checkSelfPermission(android.Manifest.permission.READ_CONTACTS) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED
        CallExperimentLog.add(
            this,
            "발신자 표시 서비스",
            "$direction, ${maskNumber(number)}, 연락처 권한 ${if (contactsPermission) "있음" else "없음"}",
        )
    }
}
