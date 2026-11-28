package dev.namecard.app

import android.app.Application
import dev.namecard.app.accounts.data.ApiAuthApi
import dev.namecard.app.accounts.data.CredentialManagerGoogleSignIn
import dev.namecard.app.accounts.data.KeystoreSessionStore
import dev.namecard.app.accounts.domain.AuthApi
import dev.namecard.app.accounts.domain.SessionHolder
import dev.namecard.app.cards.data.AndroidScanImageReader
import dev.namecard.app.cards.data.ApiCardRepository
import dev.namecard.app.calendar.data.DeviceCalendar
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.CardScanner
import dev.namecard.app.cards.domain.ScanImageReader
import dev.namecard.app.meetings.data.ApiMeetingRepository
import dev.namecard.app.meetings.data.DeviceMeetingCalendar
import dev.namecard.app.meetings.data.PrefsCalendarLinkStore
import dev.namecard.app.meetings.domain.CalendarLinkStore
import dev.namecard.app.meetings.domain.MeetingCalendar
import dev.namecard.app.meetings.domain.MeetingRepository
import dev.namecard.app.shared.createApiClient
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob

// 조립: 앱 전체에서 함께 쓰는 객체를 한 곳에서 만든다. 화면은 도메인 인터페이스로만 받는다.
class NamecardApplication : Application() {
    /** 화면이 닫혀도 끝까지 해야 하는 작업(로그아웃 뒤 정리 등)의 범위. 앱 프로세스와 함께 끝난다. */
    val appScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    /** 지금 로그인 상태. 폰에 보관한 토큰을 읽어 시작한다. */
    val sessionHolder: SessionHolder by lazy { SessionHolder(KeystoreSessionStore(this)) }

    // 모든 서버 요청에 로그인 토큰을 붙이고, 서버가 그 토큰을 받지 않으면(401) 로그아웃 상태로 바꾼다
    private val apiClient by lazy {
        createApiClient(
            baseUrl = BuildConfig.API_BASE_URL,
            tokenProvider = { sessionHolder.currentToken() },
            onUnauthorized = { sentToken -> sessionHolder.rejected(sentToken) },
        )
    }

    val authApi: AuthApi by lazy { ApiAuthApi(apiClient, BuildConfig.API_BASE_URL) }

    val googleSignIn: CredentialManagerGoogleSignIn by lazy {
        CredentialManagerGoogleSignIn(this, BuildConfig.GOOGLE_WEB_CLIENT_ID)
    }

    val meetingRepository: MeetingRepository by lazy { ApiMeetingRepository(apiClient, BuildConfig.API_BASE_URL) }

    val meetingCalendar: MeetingCalendar by lazy { DeviceMeetingCalendar(DeviceCalendar(contentResolver)) }

    /** 회의와 기기 캘린더 일정의 연결(폰 안에만 둔다). */
    val calendarLinks: CalendarLinkStore by lazy { PrefsCalendarLinkStore(this) }

    private val apiCards by lazy { ApiCardRepository(apiClient, BuildConfig.API_BASE_URL) }

    val cardRepository: CardRepository get() = apiCards

    /** 명함 촬영 인식. 명함 저장소와 같은 서버 통신 객체가 맡는다. */
    val cardScanner: CardScanner get() = apiCards

    val scanImageReader: ScanImageReader by lazy { AndroidScanImageReader(this) }
}
