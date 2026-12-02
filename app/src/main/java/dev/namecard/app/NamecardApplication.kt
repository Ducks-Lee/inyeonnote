package dev.namecard.app

import android.app.Application
import dev.namecard.app.accounts.data.ApiAuthApi
import dev.namecard.app.accounts.data.CredentialManagerGoogleSignIn
import dev.namecard.app.accounts.data.KeystoreSessionStore
import dev.namecard.app.accounts.data.PrefsDeletionMarkStore
import dev.namecard.app.accounts.domain.DeletionMarkStore
import dev.namecard.app.accounts.domain.LocalDataCleanup
import dev.namecard.app.accounts.domain.AuthApi
import dev.namecard.app.accounts.domain.SessionHolder
import dev.namecard.app.cards.data.AndroidScanImageReader
import dev.namecard.app.cards.data.ApiCardRepository
import dev.namecard.app.cards.data.CardPhotoCache
import dev.namecard.app.cards.data.ExportFileStore
import dev.namecard.app.calendar.data.DeviceCalendar
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.CardScanner
import dev.namecard.app.cards.domain.ScanImageReader
import dev.namecard.app.exchange.data.ApiExchangeRepository
import dev.namecard.app.exchange.domain.ExchangeRepository
import dev.namecard.app.meetings.data.ApiMeetingRepository
import dev.namecard.app.meetings.data.DeviceMeetingCalendar
import dev.namecard.app.meetings.data.PrefsCalendarLinkStore
import dev.namecard.app.meetings.domain.CalendarLinkStore
import dev.namecard.app.meetings.domain.MeetingCalendar
import dev.namecard.app.meetings.domain.MeetingRepository
import dev.namecard.app.recordings.data.ApiRecordingRepository
import dev.namecard.app.recordings.data.ServiceAudioRecorder
import dev.namecard.app.recordings.data.WorkManagerRecordingUploads
import dev.namecard.app.recordings.domain.AudioRecorder
import dev.namecard.app.recordings.domain.RecordingRepository
import dev.namecard.app.recordings.domain.RecordingUploads
import dev.namecard.app.relations.data.ApiRelationRepository
import dev.namecard.app.relations.data.ReminderScheduler
import dev.namecard.app.relations.data.cancelReminder
import dev.namecard.app.relations.domain.RelationRepository
import dev.namecard.app.shared.ThemeModeStore
import dev.namecard.app.shared.createApiClient
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// 조립: 앱 전체에서 함께 쓰는 객체를 한 곳에서 만든다. 화면은 도메인 인터페이스로만 받는다.
class NamecardApplication : Application() {
    /** 화면이 닫혀도 끝까지 해야 하는 작업(로그아웃 뒤 정리 등)의 범위. 앱 프로세스와 함께 끝난다. */
    val appScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    /** 지금 로그인 상태. 폰에 보관한 토큰을 읽어 시작한다. */
    val sessionHolder: SessionHolder by lazy { SessionHolder(KeystoreSessionStore(this)) }

    /** 계정 삭제 진행 표시. 삭제 요청 전에 쓰고, 로그아웃되면 폰 기록을 지운 뒤 지운다. */
    val deletionMarks: DeletionMarkStore by lazy { PrefsDeletionMarkStore(this) }

    // 사용자가 고른 화면 모드(폰 설정 따름, 라이트, 다크)
    val themeModes: ThemeModeStore by lazy { ThemeModeStore(this) }

    override fun onCreate() {
        super.onCreate()
        // 계정 삭제 진행 표시가 있는 상태에서 로그아웃되면(삭제 성공, 401 등) 폰 기록을 지운다. 앱이 켜져 있는 동안 지켜본다
        appScope.launch { LocalDataCleanup(sessionHolder, deletionMarks, ::clearLocalAccountData).watch() }
        // 인맥 관리: 하루 한 번 연락할 사람을 계산하는 검사를 예약한다(이미 예약돼 있으면 그대로 둔다)
        reminderScheduler.ensureScheduled()
        // 로그아웃하거나 계정이 바뀌면 이전 계정의 연락 알림을 지우고, 로그인하면 검사 예약을 다시 확인한다
        appScope.launch {
            var previous = sessionHolder.currentToken()
            sessionHolder.session.collect { session ->
                val token = session?.token
                if (token != previous) {
                    if (previous != null) {
                        cancelReminder(this@NamecardApplication)
                        reminderScheduler.forgetNotified()
                    }
                    if (token != null) reminderScheduler.ensureScheduled()
                    previous = token
                }
            }
        }
    }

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

    /** 회의 녹음 요약: 서버 주소, 녹음기(앞에서 도는 서비스), 녹음 파일 올리기(예약 작업). */
    val recordingRepository: RecordingRepository by lazy { ApiRecordingRepository(apiClient, BuildConfig.API_BASE_URL) }
    val audioRecorder: AudioRecorder by lazy { ServiceAudioRecorder(this) }
    val recordingUploads: RecordingUploads by lazy { WorkManagerRecordingUploads(this) }

    val relationRepository: RelationRepository by lazy { ApiRelationRepository(apiClient, BuildConfig.API_BASE_URL) }

    /** 명함 교환: 내 전자명함, 웹 명함 미리보기, 교환 요청. */
    val exchangeRepository: ExchangeRepository by lazy { ApiExchangeRepository(apiClient, BuildConfig.API_BASE_URL) }

    /** 하루 한 번 검사 예약과 알림 시각(폰 안에만 둔다). */
    val reminderScheduler: ReminderScheduler by lazy { ReminderScheduler(this) }

    private val apiCards by lazy { ApiCardRepository(apiClient, BuildConfig.API_BASE_URL) }

    val cardRepository: CardRepository get() = apiCards

    /** 명함 사진을 메모리에만 잠깐 두는 곳. 목록과 명함 화면이 같이 쓴다. */
    val cardPhotos: CardPhotoCache by lazy { CardPhotoCache(apiCards) }

    /** 명함 촬영 인식. 명함 저장소와 같은 서버 통신 객체가 맡는다. */
    val cardScanner: CardScanner get() = apiCards

    val scanImageReader: ScanImageReader by lazy { AndroidScanImageReader(this) }

    /**
     * 계정을 지운 뒤 이 폰에 남은 기록을 지운다: 내보내기 임시 파일, 메모리의 명함 사진, 구글 로그인 선택 상태, 연락 알림 예약과 시각.
     * 회의와 캘린더 일정의 연결 기록은 남긴다. 캘린더에 쓴 일정과 저장하거나 보낸 파일도 앱 밖이라 남는다.
     */
    suspend fun clearLocalAccountData() {
        withContext(Dispatchers.IO) {
            ExportFileStore(this@NamecardApplication).apply {
                clearPending()
                clearShared()
            }
        }
        cardPhotos.clear()
        googleSignIn.clearState()
        reminderScheduler.clear()
        cancelReminder(this)
    }
}
