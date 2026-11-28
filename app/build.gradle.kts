import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.compose.compiler)
    alias(libs.plugins.kotlin.serialization)
}

// 구글 로그인 웹 클라이언트 ID. PC마다 두는 local.properties(저장소에서 제외됨)의 GOOGLE_WEB_CLIENT_ID에서 읽는다.
// 비밀값은 아니지만 사용자 개인의 구글 클라우드 프로젝트에 묶인 값이라 저장소에 고정하지 않는다.
val localProperties = Properties().apply {
    val file = rootProject.file("local.properties")
    if (file.exists()) file.inputStream().use { load(it) }
}
val googleWebClientId: String = localProperties.getProperty("GOOGLE_WEB_CLIENT_ID", "")

android {
    namespace = "dev.namecard.app"
    // Compose 1.13은 API 37.1 이상으로 컴파일해야 해서 37.2를 쓴다
    compileSdk {
        version = release(37) {
            minorApiLevel = 2
        }
    }
    buildToolsVersion = "37.0.0"

    defaultConfig {
        applicationId = "dev.namecard.app"
        minSdk = 26
        targetSdk = 37
        versionCode = 1
        versionName = "0.1.0"
        // 비어 있으면 로그인 화면이 "로그인 설정이 없습니다"를 보여 준다
        buildConfigField("String", "GOOGLE_WEB_CLIENT_ID", "\"$googleWebClientId\"")
    }

    buildTypes {
        debug {
            // 폰에서 adb reverse tcp:8000 tcp:8000 으로 PC의 개발 서버에 연결한다
            buildConfigField("String", "API_BASE_URL", "\"http://localhost:8000\"")
        }
        release {
            // 운영 서버(HTTPS) 주소는 서버를 올릴 곳이 정해지면 넣는다
            buildConfigField("String", "API_BASE_URL", "\"\"")
        }
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.ui.tooling.preview)
    debugImplementation(libs.androidx.compose.ui.tooling)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.ktor.client.core)
    implementation(libs.ktor.client.okhttp)
    implementation(libs.ktor.client.content.negotiation)
    implementation(libs.ktor.serialization.kotlinx.json)
    implementation(libs.kotlinx.serialization.json)
    // 구글 로그인: 안드로이드 기본 로그인 기능(Credential Manager)과 구글 ID 토큰 받기
    implementation(libs.androidx.credentials)
    implementation(libs.androidx.credentials.play.services.auth)
    implementation(libs.googleid)
    // 명함 촬영: 구글 문서 스캐너(명함 테두리를 찾아 잘라 주고 바로 세운다). 카메라 권한이 필요 없다
    implementation(libs.mlkit.document.scanner)
    // 인맥 관리 알림: 하루 한 번 깨어나 연락할 사람을 계산한다
    implementation(libs.androidx.work.runtime.ktx)
    // 명함 교환: 웹 명함 주소를 QR로 그리기(zxing), 카메라 권한 없이 QR 읽기(구글 코드 스캐너)
    implementation(libs.zxing.core)
    implementation(libs.mlkit.code.scanner)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.ktor.client.mock)
}
