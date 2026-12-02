# 안드로이드 앱 구조와 권한

## 이 프로젝트에서 어디에 쓰나

카메라, 마이크, NFC, 캘린더를 쓰려면 Manifest에 권한을 선언해야 한다.

- 그중 카메라, 마이크, 캘린더는 실행 중에 사용자 허락도 받아야 한다.
- NFC는 선언만 하면 된다.
- 빌드 설정과 폰에서 실행하는 방법도 여기서 익힌다.

## 핵심 개념

1. **프로젝트 구성**: `app/src/main/AndroidManifest.xml`(앱 정보와 권한), `app/build.gradle.kts`(빌드 설정과 라이브러리), `app/src/main/java/...`(Kotlin 코드).
2. **Gradle**: 빌드 도구다. 라이브러리를 `dependencies`에 적으면 내려받아 붙인다. `minSdk`(지원하는 가장 낮은 안드로이드 버전), `targetSdk`(맞춰 만든 버전), `compileSdk`(빌드에 쓰는 버전)를 정한다.
3. **Activity**: 앱의 화면 진입점. Compose 앱은 보통 Activity 하나에 화면을 모두 그린다.
4. **권한 두 단계**: ① Manifest에 `uses-permission`으로 선언 ② 위험한 권한(카메라, 마이크, 캘린더)은 실행 중에 사용자에게 허락을 받는다. NFC는 선언만 하면 된다.
5. **폰에서 실행**: 폰의 개발자 옵션에서 USB 디버깅을 켜고 연결하면 Android Studio의 실행 버튼으로 설치된다. `adb devices`로 연결을 확인한다.

## 코드 예시

Manifest에 권한 선언:

```xml
<uses-permission android:name="android.permission.CAMERA" />
<uses-permission android:name="android.permission.RECORD_AUDIO" />
<uses-permission android:name="android.permission.READ_CALENDAR" />
<uses-permission android:name="android.permission.WRITE_CALENDAR" />
<uses-permission android:name="android.permission.NFC" />
<uses-permission android:name="android.permission.INTERNET" />
```

Compose 화면에서 캘린더 권한 요청:

```kotlin
@Composable
fun CalendarPermissionButton(onGranted: () -> Unit) {
    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { result ->
        // 요청을 취소하면 빈 결과가 올 수 있어서 권한마다 직접 확인한다
        val granted = result[Manifest.permission.READ_CALENDAR] == true &&
            result[Manifest.permission.WRITE_CALENDAR] == true
        if (granted) onGranted()
    }
    Button(onClick = {
        launcher.launch(arrayOf(
            Manifest.permission.READ_CALENDAR,
            Manifest.permission.WRITE_CALENDAR,
        ))
    }) { Text("캘린더 연결") }
}
```

## 더 볼 공식 문서

- [앱 기본 구조](https://developer.android.com/guide/components/fundamentals)
- [앱 권한 요청](https://developer.android.com/training/permissions/requesting)
- [실제 기기에서 앱 실행](https://developer.android.com/studio/run/device)
- [빌드 설정](https://developer.android.com/build)
