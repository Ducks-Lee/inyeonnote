package dev.namecard.app.shared

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings

/** 화면 안의 Context에서 Activity를 찾는다. */
tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

/**
 * 권한 요청이 거절된 직후에 부른다. 안드로이드가 더는 권한 창을 띄우지 않는 상태면 true.
 * 이때는 앱이 다시 요청해도 창이 뜨지 않아, 사용자가 폰 설정에서 직접 켜야 한다.
 */
fun isPermissionBlocked(context: Context, permissions: List<String>): Boolean {
    val activity = context.findActivity() ?: return false
    return permissions.any { permission ->
        context.checkSelfPermission(permission) != PackageManager.PERMISSION_GRANTED &&
            !activity.shouldShowRequestPermissionRationale(permission)
    }
}

/** 이 앱의 설정 화면(권한을 켜고 끄는 곳)을 연다. */
fun openAppSettings(context: Context) {
    val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null))
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    try {
        context.startActivity(intent)
    } catch (e: RuntimeException) {
        // 설정 화면을 열 수 없는 폰이면 안내 문구만 남긴다
    }
}
