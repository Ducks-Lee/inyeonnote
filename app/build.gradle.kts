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

// 개발 빌드가 붙을 PC 개발 서버의 주소(포트 8000). local.properties의 DEV_SERVER_HOST에 PC의 집 안 네트워크 주소(공유기가 준 주소, 예: 192.168.0.10)를
// 넣으면 같은 공유기에 붙은 폰이 USB 없이 접속한다. 서버는 --host 0.0.0.0으로 띄우고 PC 방화벽에서 8000번을 열어 둔다.
// 비워 두면 localhost다(USB로 잇고 adb reverse tcp:8000 tcp:8000).
val devServerHost: String = localProperties.getProperty("DEV_SERVER_HOST", "").trim().ifEmpty { "localhost" }
require(Regex("[A-Za-z0-9.-]+").matches(devServerHost)) { "DEV_SERVER_HOST에는 주소만 적는다(http://나 포트 없이): $devServerHost" }

// 개발 빌드만 http를 허용할 주소 목록(네트워크 보안 설정). 주소가 local.properties에 따라 바뀌므로 빌드 때 만든다
val devNetworkResDir = layout.buildDirectory.dir("generated/devNetwork/res").get().asFile
devNetworkResDir.resolve("xml/network_security_config.xml").apply {
    parentFile.mkdirs()
    val hosts = linkedSetOf("localhost", "127.0.0.1", devServerHost)
    val domains = hosts.joinToString("") { "        <domain includeSubdomains=\"false\">$it</domain>\n" }
    writeText(
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" +
            "<!-- 빌드 때 만든 파일(app/build.gradle.kts). 개발 빌드 전용: 개발 서버 주소만 http를 허용하고, 그 밖의 주소는 HTTPS만 쓴다. -->\n" +
            "<network-security-config>\n" +
            "    <domain-config cleartextTrafficPermitted=\"true\">\n" +
            domains +
            "    </domain-config>\n" +
            "</network-security-config>\n",
    )
}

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
            // PC의 개발 서버. 주소는 위 devServerHost 설명 참고
            buildConfigField("String", "API_BASE_URL", "\"http://$devServerHost:8000\"")
            // 앱 링크(웹 명함 주소를 누르면 앱이 열림)는 공유 주소(API_BASE_URL)와 같은 방식·도메인이어야 한다.
            // 개발 빌드는 http라 폰이 자동 확인을 하지 않는다. 앱 정보의 "지원되는 링크 열기"를 켜거나 adb로 시험한다
            manifestPlaceholders["appLinkScheme"] = "http"
            manifestPlaceholders["appLinkHost"] = devServerHost
        }
        release {
            // 운영 서버(HTTPS) 주소는 서버를 올릴 곳이 정해지면 넣는다
            buildConfigField("String", "API_BASE_URL", "\"\"")
            // 운영 도메인이 정해지면 API_BASE_URL과 같은 도메인으로 바꾼다. 그때까지는 어떤 주소와도 맞지 않는 예약 도메인
            manifestPlaceholders["appLinkScheme"] = "https"
            manifestPlaceholders["appLinkHost"] = "namecard.invalid"
        }
    }

    sourceSets {
        getByName("debug") { res.srcDir(devNetworkResDir) }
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
