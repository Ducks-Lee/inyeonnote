package dev.namecard.app

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.createSavedStateHandle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.NavDestination.Companion.hasRoute
import androidx.navigation.compose.rememberNavController
import androidx.navigation.toRoute
import dev.namecard.app.accounts.ui.AccountScreen
import dev.namecard.app.accounts.ui.AccountViewModel
import dev.namecard.app.accounts.ui.LoginScreen
import dev.namecard.app.accounts.ui.LoginViewModel
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.domain.incomingNoteText
import dev.namecard.app.cards.ui.CardDetailScreen
import dev.namecard.app.cards.ui.CardExportHost
import dev.namecard.app.cards.ui.CardDetailViewModel
import dev.namecard.app.cards.ui.CardEditScreen
import dev.namecard.app.cards.ui.CardEditViewModel
import dev.namecard.app.cards.ui.CardListScreen
import dev.namecard.app.cards.ui.CardListViewModel
import dev.namecard.app.cards.ui.CardMergeScreen
import dev.namecard.app.cards.ui.CardMergeViewModel
import dev.namecard.app.cards.ui.ShareToCardScreen
import dev.namecard.app.exchange.data.NfcReading
import dev.namecard.app.exchange.domain.ExchangeChannel
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.exchange.domain.WebCardLink
import dev.namecard.app.exchange.ui.CardPreviewScreen
import dev.namecard.app.exchange.ui.ExchangeBadgeViewModel
import dev.namecard.app.exchange.ui.ExchangeHomeScreen
import dev.namecard.app.exchange.ui.IncomingScreen
import dev.namecard.app.exchange.ui.IncomingViewModel
import dev.namecard.app.exchange.ui.MyCardScreen
import dev.namecard.app.exchange.ui.MyCardViewModel
import dev.namecard.app.exchange.ui.NfcReceiveScreen
import dev.namecard.app.exchange.ui.PreviewViewModel
import dev.namecard.app.meetings.ui.CardMeetingsSection
import dev.namecard.app.meetings.ui.MeetingEditScreen
import dev.namecard.app.meetings.ui.MeetingEditViewModel
import dev.namecard.app.meetings.ui.MeetingListScreen
import dev.namecard.app.meetings.ui.MeetingListViewModel
import dev.namecard.app.notices.ui.NoticeScreen
import dev.namecard.app.recordings.ui.RecordingSection
import dev.namecard.app.recordings.ui.RecordingViewModel
import dev.namecard.app.notices.ui.NoticeViewModel
import dev.namecard.app.relations.data.EXTRA_OPEN_OVERDUE
import dev.namecard.app.relations.data.RelationNoticeBridge
import dev.namecard.app.relations.ui.CardRelationSection
import dev.namecard.app.relations.ui.CardRelationViewModel
import dev.namecard.app.relations.ui.GroupFilterBar
import dev.namecard.app.relations.ui.GroupFilterViewModel
import dev.namecard.app.relations.ui.OverdueScreen
import dev.namecard.app.relations.ui.OverdueViewModel
import dev.namecard.app.relations.ui.RelationHomeScreen
import dev.namecard.app.relations.ui.RelationHomeViewModel
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Icon
import androidx.compose.ui.graphics.vector.ImageVector
import dev.namecard.app.shared.ui.NamecardInk
import dev.namecard.app.shared.ui.NamecardTheme
import dev.namecard.app.shared.ui.ThemeMode
import dev.namecard.app.shared.ui.NamecardYellow
import dev.namecard.app.shared.ui.TabIcons
import dev.namecard.app.shared.ui.SettingsScreen
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.navigation.NavDestination
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavHostController
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import kotlinx.coroutines.flow.first
import kotlinx.serialization.Serializable

// 앱 공통: 진입 화면과 기능 사이 화면 이동. 각 기능의 화면은 기능 패키지(accounts/, cards/, meetings/)에 있다.
// 로그인하지 않았으면 로그인 화면만 보이고, 로그인하면 명함 목록부터 보인다.
// 아래쪽 탭 4개(명함, 교환, 회의, 인맥)는 사용자 여정의 네 단계와 같다. 탭 막대는 각 탭의 첫 화면에서만 보인다.
// 화면 지도와 규칙: docs/screens.md

@Serializable private data object CardListRoute
// askMerge: 새 명함을 저장한 직후면 true. 같은 사람으로 보이는 명함이 있으면 합칠지 묻는다
@Serializable private data class CardDetailRoute(val id: String, val askMerge: Boolean = false)
// 다른 앱에서 [보내기]로 받은 글을 붙일 명함 고르기
@Serializable private data object ShareToCardRoute
// 공지(여러 사람에게 같은 글을 문자나 카카오톡으로 보내기)
@Serializable private data object NoticeRoute
@Serializable private data class CardEditRoute(val id: String? = null) // id가 없으면 새 명함
// 두 명함 비교·합치기. firstId: 보던 명함, secondId: 고른 후보
@Serializable private data class CardMergeRoute(val firstId: String, val secondId: String)
@Serializable private data object MeetingListRoute
// id가 없으면 새 회의. cardId: 명함 화면에서 들어오면 그 사람을 참석자로 미리 고른다
@Serializable private data class MeetingEditRoute(val id: String? = null, val cardId: String? = null)
@Serializable private data object AccountRoute
// [설정] 화면(화면 모드, 파일로 내보내기, 계정). 명함 목록 위쪽 톱니바퀴 버튼으로 들어간다
@Serializable private data object SettingsRoute
// 인맥 관리: 알림 설정과 관계 분류 편집, "오래 연락 안 한 사람" 목록(연락 알림을 누르면 여기로 온다)
@Serializable private data object RelationHomeRoute
@Serializable private data object OverdueRoute
// 명함 교환: 내 전자명함(QR, 링크, NFC로 주기), 웹 명함 미리보기(주소 값과 읽은 방법), 받은 교환 요청, NFC로 받기
@Serializable private data object MyCardRoute
@Serializable private data class CardPreviewRoute(val token: String, val channel: String)
@Serializable private data object IncomingRoute
@Serializable private data object NfcReceiveRoute

// 개발 빌드 전용 NFC 교환 실험 화면. 코드는 app/src/debug에만 있어 이름으로만 연다
private const val NFC_EXPERIMENT_ACTIVITY = "dev.namecard.app.experiment.nfc.NfcExperimentActivity"
// [교환] 탭 첫 화면: 주는 길(내 명함)과 받는 길(QR 읽기, NFC로 받기), 받은 교환 요청
@Serializable private data object ExchangeHomeRoute

/** 아래쪽 탭. 각 탭의 첫 화면 경로와 이름. 순서가 막대에 보이는 순서다. */
private enum class AppTab(val label: String, val icon: ImageVector, val route: Any, val isAt: (NavDestination) -> Boolean) {
    CARDS("명함", TabIcons.Card, CardListRoute, { it.hasRoute<CardListRoute>() }),
    EXCHANGE("교환", TabIcons.Exchange, ExchangeHomeRoute, { it.hasRoute<ExchangeHomeRoute>() }),
    MEETINGS("회의", TabIcons.Meeting, MeetingListRoute, { it.hasRoute<MeetingListRoute>() }),
    RELATIONS("인맥", TabIcons.People, RelationHomeRoute, { it.hasRoute<RelationHomeRoute>() }),
}

/**
 * 탭으로 옮겨 간다. 안드로이드 표준 방식: 시작 화면(명함 목록)만 남기고 지금 탭의 화면들은 저장해 두며,
 * 그 탭에 저장해 둔 화면이 있으면 되살린다. 같은 탭을 다시 눌러도 화면이 겹쳐 쌓이지 않는다.
 * 그래서 명함이 아닌 탭에서 뒤로 가기를 누르면 명함 탭으로 간다.
 */
private fun NavHostController.openTab(tab: AppTab) {
    navigate(tab.route) {
        popUpTo(graph.findStartDestination().id) { saveState = true }
        launchSingleTop = true
        restoreState = true
    }
}

class MainActivity : ComponentActivity() {
    // 앱이 이미 떠 있을 때 [보내기]로 들어온 글. 화면 쪽에서 받아 가면 비운다
    private val newShared = mutableStateOf<String?>(null)

    // 연락 알림을 눌러 열렸으면 참. 화면 쪽에서 "오래 연락 안 한 사람" 화면을 연 뒤 거짓으로 돌린다
    private val openOverdue = mutableStateOf(false)

    // 앱이 이미 떠 있을 때 웹 명함 주소로 들어온 주소 값. 화면 쪽에서 받아 가면 비운다
    private val newLink = mutableStateOf<String?>(null)

    // 앱이 앞에 있는 동안 NFC 읽기 모드를 잡아 둔다. 맞댄 상대 폰 때문에 시스템 "비어있는 태그" 창이 뜨지 않게 하기 위해서다.
    // 읽힌 태그는 무시한다. 내 명함 화면은 상대가 읽을 수 있게 이것을 잠시 끈다(NfcReading.pause)
    private var quietNfc: NfcReading.Hold? = null

    override fun onResume() {
        super.onResume()
        if (quietNfc == null) quietNfc = NfcReading.holdQuietly(this)
    }

    // 돌아오는 순간에 켠 읽기 모드는 거절될 수 있어, 창이 초점을 받으면 한 번 더 켠다(NfcReading.reapply)
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus) return
        // 앱을 연 채 알림 창에서 NFC를 켜면 onResume을 거치지 않는다. 그때는 여기서 잡는다
        if (quietNfc == null) quietNfc = NfcReading.holdQuietly(this)
        NfcReading.reapply(this)
    }

    override fun onPause() {
        quietNfc?.let(NfcReading::release)
        quietNfc = null
        super.onPause()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        sharedTextOf(intent)?.let { newShared.value = it }
        if (intent.getBooleanExtra(EXTRA_OPEN_OVERDUE, false)) openOverdue.value = true
        linkTokenOf(intent)?.let { newLink.value = it }
    }

    /**
     * 웹 명함 주소로 열렸으면 주소 값을 돌려준다. 이 앱 서버의 웹 명함 주소가 아니거나(다른 사이트, 주소 값 형식이 틀림)
     * 연락처 파일(.vcf)이면 앱에서 다루지 않고 브라우저로 넘긴 뒤 null.
     */
    private fun linkTokenOf(intent: Intent): String? {
        val uri = intent.data?.takeIf { intent.action == Intent.ACTION_VIEW } ?: return null
        WebCardLink.tokenOf(uri.toString(), BuildConfig.API_BASE_URL)?.let { return it }
        openInBrowser(uri)
        return null
    }

    // 개발 빌드가 같은 공유기의 PC 서버(localhost가 아닌 주소)에 붙을 때, 안드로이드 17부터는 집 안 네트워크 접근 권한이 있어야 한다.
    // 없으면 권한 창 없이 "서버에 연결하지 못했습니다"만 떠서, 앱을 켤 때 직접 묻는다. 정식 빌드는 이 권한을 선언하지 않으므로 묻지 않는다
    private fun askLocalNetworkForDevServer() {
        if (!BuildConfig.DEBUG || android.os.Build.VERSION.SDK_INT < 37) return
        val host = Uri.parse(BuildConfig.API_BASE_URL).host ?: return
        if (host == "localhost" || host == "127.0.0.1") return
        val permission = "android.permission.ACCESS_LOCAL_NETWORK"
        if (checkSelfPermission(permission) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(permission), 0)
        }
    }

    private fun openInBrowser(uri: Uri) {
        // 브라우저 앱을 골라 연다. 그냥 보내면 같은 주소를 받는 이 앱이 다시 받을 수 있다
        val view = Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE)
        view.selector = Intent.makeMainSelectorActivity(Intent.ACTION_MAIN, Intent.CATEGORY_APP_BROWSER)
        try {
            startActivity(view)
        } catch (_: ActivityNotFoundException) {
            // 브라우저가 없는 폰이면 할 수 있는 일이 없다
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val app = application as NamecardApplication
        val googleSource = app.googleSignIn.sourceFor(this)
        // 다른 앱에서 [보내기]로 글을 받아 열렸는지. 화면이 다시 만들어질 때는 아래 rememberSaveable이 이어서 들고 있다
        val sharedText = if (savedInstanceState == null) intent?.let(::sharedTextOf) else null
        if (savedInstanceState == null && intent?.getBooleanExtra(EXTRA_OPEN_OVERDUE, false) == true) openOverdue.value = true
        // 웹 명함 주소로 열렸는지. 앱에서 다루지 않는 주소(연락처 파일 등)로만 열렸으면 브라우저로 넘기고 닫는다
        val linkToken = if (savedInstanceState == null) intent?.let(::linkTokenOf) else null
        if (savedInstanceState == null && linkToken == null && intent?.action == Intent.ACTION_VIEW && intent?.data != null) {
            finish()
            return
        }
        if (savedInstanceState == null) askLocalNetworkForDevServer()
        setContent {
            // 로그인 전에 웹 명함 주소로 열렸으면 로그인한 뒤 이어서 미리보기를 연다
            var pendingLink by rememberSaveable { mutableStateOf(linkToken) }
            val linkArrived = newLink.value
            LaunchedEffect(linkArrived) {
                if (linkArrived != null) {
                    pendingLink = linkArrived
                    newLink.value = null
                }
            }
            // 로그인 전에 받았으면 로그인한 뒤 이어서 명함을 고르게 한다
            var incoming by rememberSaveable { mutableStateOf(sharedText) }
            // 글을 받으려고 새로 열린 화면이면 취소할 때 닫아서 보낸 앱으로 돌아간다. 이미 쓰던 화면이면 닫지 않는다
            var finishOnCancel by rememberSaveable { mutableStateOf(sharedText != null) }
            val arrived = newShared.value
            LaunchedEffect(arrived) {
                if (arrived != null) {
                    incoming = arrived
                    finishOnCancel = false
                    newShared.value = null
                }
            }
            // 앱 전체 테마(색, 모서리, 글자). 사용자가 고른 화면 모드를 따르고, 기본은 기기의 어두운 모드를 따른다
            val themeMode by app.themeModes.mode.collectAsStateWithLifecycle()
            val darkTheme = themeMode.isDark(androidx.compose.foundation.isSystemInDarkTheme())
            // 상태 표시줄과 이동 막대의 아이콘 색도 앱 화면 색에 맞춘다(폰은 밝은데 앱만 어두울 때 아이콘이 안 보이지 않게)
            androidx.compose.runtime.DisposableEffect(darkTheme) {
                val style = SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT) { darkTheme }
                enableEdgeToEdge(statusBarStyle = style, navigationBarStyle = style)
                onDispose {}
            }
            NamecardTheme(darkTheme = darkTheme) {
                val session by app.sessionHolder.session.collectAsStateWithLifecycle()
                if (session == null) {
                    LoginScreen(viewModel { LoginViewModel(app.authApi, app.sessionHolder) }, googleSource)
                } else {
                    AppNavigation(
                        app,
                        // 계정이 바뀌면 받은 교환 요청 수를 새로 센다(앞 계정의 숫자가 남지 않게)
                        sessionKey = session!!.token.hashCode(),
                        incoming = incoming,
                        onIncomingPicked = { incoming = null; finishOnCancel = false },
                        onIncomingCancelled = {
                            incoming = null
                            if (finishOnCancel) finish()
                        },
                        openOverdue = openOverdue.value,
                        onOverdueOpened = { openOverdue.value = false },
                        openLink = pendingLink,
                        onLinkOpened = { pendingLink = null },
                    ) {
                        AccountViewModel(
                            app.authApi, app.sessionHolder, app.googleSignIn::clearState, app.appScope,
                            deletionMarks = app.deletionMarks,
                        )
                    }
                }
            }
        }
    }
}

/** 다른 앱에서 [보내기](글)로 열렸으면 받은 글, 아니면 null. */
private fun sharedTextOf(intent: Intent): String? {
    if (intent.action != Intent.ACTION_SEND || intent.type?.startsWith("text/") != true) return null
    return incomingNoteText(intent.getStringExtra(Intent.EXTRA_SUBJECT), intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString())
}

@Composable
private fun AppNavigation(
    app: NamecardApplication,
    sessionKey: Int,
    incoming: String?,
    onIncomingPicked: () -> Unit,
    onIncomingCancelled: () -> Unit,
    openOverdue: Boolean,
    onOverdueOpened: () -> Unit,
    openLink: String?,
    onLinkOpened: () -> Unit,
    accountViewModel: () -> AccountViewModel,
) {
    val repository: CardRepository = app.cardRepository
    val nav = rememberNavController()
    // 고른 명함 화면에 받은 글을 한 번만 넘긴다. 이동 경로에 싣지 않는 것은 앱이 되살아날 때 같은 글로 메모 창이 다시 열리지 않게 하려는 것이다.
    // 넘긴 뒤에는 명함 화면 상태가 저장해 두고, 저장하거나 취소하면 지운다
    val handoff = remember { NoteHandoff() }
    // 받은 글이 있으면 명함 고르기 화면을 한 번 연다. 화면이 다시 만들어져 이미 열려 있으면 다시 열지 않는다
    // 아래 세 이동은 화면 이동 그래프가 준비된 뒤에 한다. 앱이 꺼져 있다가 링크·공유·알림으로 열리면
    // 탭 틀(Scaffold) 안의 NavHost가 아직 그려지기 전일 수 있다. 첫 화면이 생길 때까지 기다린다
    LaunchedEffect(incoming) {
        if (incoming != null) nav.currentBackStackEntryFlow.first()
        if (incoming != null && nav.currentBackStackEntry?.destination?.hasRoute<ShareToCardRoute>() != true) {
            nav.navigate(ShareToCardRoute)
        }
    }
    // 연락 알림을 눌러 들어왔으면 [인맥] 탭으로 옮긴 뒤 그 안의 "오래 연락 안 한 사람" 화면을 연다
    LaunchedEffect(openOverdue) {
        if (openOverdue) {
            nav.currentBackStackEntryFlow.first()
            if (nav.currentBackStackEntry?.destination?.hasRoute<OverdueRoute>() != true) {
                nav.openTab(AppTab.RELATIONS)
                // 인맥 탭에 저장해 둔 화면이 이미 그 화면이면 다시 쌓지 않는다
                if (nav.currentBackStackEntry?.destination?.hasRoute<OverdueRoute>() != true) nav.navigate(OverdueRoute)
            }
            onOverdueOpened()
        }
    }
    // 받은 교환 요청 수. [교환] 탭의 배지와 교환 첫 화면이 같은 값을 쓴다
    val badge = viewModel(key = "exchange-badge-$sessionKey") { ExchangeBadgeViewModel(app.exchangeRepository) }
    val current by nav.currentBackStackEntryAsState()
    val tab = current?.destination?.let { d -> AppTab.entries.firstOrNull { it.isAt(d) } }
    // 탭 첫 화면으로 올 때(승인하거나 거절하고 돌아온 경우 포함)와, 탭 첫 화면을 보던 중 앱으로 돌아올 때 다시 센다
    LaunchedEffect(tab) { if (tab != null) badge.refresh() }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { if (tab != null) badge.refresh() }
    val count by badge.count.collectAsStateWithLifecycle()
    // 웹 명함 주소로 들어왔으면 그 명함의 미리보기를 연다(읽은 방법: 링크)
    LaunchedEffect(openLink) {
        if (openLink != null) {
            nav.currentBackStackEntryFlow.first()
            nav.navigate(CardPreviewRoute(openLink, ExchangeChannel.LINK.wire))
            onLinkOpened()
        }
    }
    Scaffold(
        // 화면 가장자리 여백은 각 화면이 맡는다. 바깥 틀은 탭 막대 높이만큼만 비운다
        contentWindowInsets = WindowInsets(0),
        bottomBar = {
            if (tab != null) {
                NavigationBar(containerColor = MaterialTheme.colorScheme.surface) {
                    AppTab.entries.forEach { item ->
                        NavigationBarItem(
                            selected = item == tab,
                            onClick = { if (item != tab) nav.openTab(item) },
                            icon = {
                                // 글자 이름이 바로 아래에 붙으므로 아이콘의 읽어 주기 설명은 비운다
                                if (item == AppTab.EXCHANGE && count > 0) {
                                    BadgedBox(badge = { Badge { Text("$count") } }) { Icon(item.icon, contentDescription = null) }
                                } else {
                                    Icon(item.icon, contentDescription = null)
                                }
                            },
                            label = { Text(item.label) },
                            // 선택된 탭: 노란 알약 바탕 위 검은 아이콘, 이름은 굵게
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = NamecardInk,
                                indicatorColor = NamecardYellow,
                                selectedTextColor = MaterialTheme.colorScheme.onSurface,
                                unselectedIconColor = MaterialTheme.colorScheme.onSurfaceVariant,
                                unselectedTextColor = MaterialTheme.colorScheme.onSurfaceVariant,
                            ),
                        )
                    }
                }
            }
        },
    ) { inner ->
    // 탭 막대가 차지한 아래쪽(시스템 이동 막대 포함)은 안쪽 화면이 다시 비우지 않게 쓴 것으로 표시한다
    NavHost(nav, startDestination = CardListRoute, modifier = Modifier.padding(inner).consumeWindowInsets(inner)) {
        composable<CardListRoute> {
            val filter = viewModel { GroupFilterViewModel(app.relationRepository) }
            val filterState by filter.state.collectAsStateWithLifecycle()
            CardListScreen(
                viewModel = viewModel { CardListViewModel(repository) },
                photos = app.cardPhotos,
                onOpen = { nav.navigate(CardDetailRoute(it)) },
                onAdd = { nav.navigate(CardEditRoute()) },
                onSettings = { nav.navigate(SettingsRoute) },
                filterContent = { GroupFilterBar(filter) },
                allowedIds = filterState.allowedIds,
            )
        }
        composable<ExchangeHomeRoute> {
            val context = LocalContext.current
            ExchangeHomeScreen(
                badge = badge,
                apiBase = BuildConfig.API_BASE_URL,
                onMyCard = { nav.navigate(MyCardRoute) },
                onIncoming = { nav.navigate(IncomingRoute) },
                onNfc = { nav.navigate(NfcReceiveRoute) },
                onToken = { nav.navigate(CardPreviewRoute(it, ExchangeChannel.QR.wire)) },
                // 개발 빌드에만 있는 NFC 교환 실험 화면(app/src/debug). 정식 빌드에는 그 화면이 없어 버튼도 넘기지 않는다
                onNfcExperiment = if (BuildConfig.DEBUG) {
                    { context.startActivity(Intent().setClassName(context, NFC_EXPERIMENT_ACTIVITY)) }
                } else {
                    null
                },
            )
        }
        composable<MyCardRoute> {
            MyCardScreen(
                viewModel = viewModel {
                    MyCardViewModel(
                        app.exchangeRepository, BuildConfig.API_BASE_URL, scanner = app.cardScanner, imageReader = app.scanImageReader,
                    )
                },
                onBack = { nav.popBackStack() },
                apiBase = BuildConfig.API_BASE_URL,
                // 맞댄 상대가 자기 주소도 보내 왔다(한 번 접촉 쌍방향). 내 명함 화면을 닫고 상대 명함 미리보기로 간다
                onPeerToken = { token ->
                    nav.navigate(CardPreviewRoute(token, ExchangeChannel.NFC.wire)) { popUpTo<MyCardRoute> { inclusive = true } }
                },
            )
        }
        composable<CardPreviewRoute> { entry ->
            val route = entry.toRoute<CardPreviewRoute>()
            val channel = ExchangeChannel.entries.firstOrNull { it.wire == route.channel } ?: ExchangeChannel.QR
            CardPreviewScreen(
                viewModel = viewModel { PreviewViewModel(app.exchangeRepository, route.token, channel) },
                onBack = { nav.popBackStack() },
                onMyCard = { nav.navigate(MyCardRoute) },
                onOpenCard = { nav.navigate(CardDetailRoute(it)) { popUpTo<CardPreviewRoute> { inclusive = true } } },
                holdNfcReading = channel == ExchangeChannel.NFC,
            )
        }
        composable<IncomingRoute> {
            IncomingScreen(
                viewModel = viewModel { IncomingViewModel(app.exchangeRepository) },
                onBack = { nav.popBackStack() },
                onOpenCard = { nav.navigate(CardDetailRoute(it)) },
            )
        }
        composable<NfcReceiveRoute> {
            NfcReceiveScreen(
                apiBase = BuildConfig.API_BASE_URL,
                onBack = { nav.popBackStack() },
                // 읽은 뒤에는 받기 화면을 닫고 미리보기로 간다(뒤로 가면 교환 첫 화면)
                onToken = { token ->
                    nav.navigate(CardPreviewRoute(token, ExchangeChannel.NFC.wire)) { popUpTo<NfcReceiveRoute> { inclusive = true } }
                },
                // 맞댈 때 상대에게도 내 명함 주소를 보낸다. 내 전자명함이 없거나 못 불러오면 읽기만 한다
                loadOwnLink = {
                    try {
                        app.exchangeRepository.myCard()?.let { WebCardLink.build(BuildConfig.API_BASE_URL, it.linkToken) }
                    } catch (e: ExchangeError) {
                        null
                    }
                },
            )
        }
        composable<RelationHomeRoute> {
            RelationHomeScreen(
                viewModel = viewModel { RelationHomeViewModel(app.relationRepository, app.reminderScheduler) },
                onBack = null,
                onOverdue = { nav.navigate(OverdueRoute) },
                onNotice = { nav.navigate(NoticeRoute) },
            )
        }
        composable<OverdueRoute> {
            OverdueScreen(
                viewModel = viewModel { OverdueViewModel(app.relationRepository) },
                onBack = { if (!nav.popBackStack()) nav.openTab(AppTab.RELATIONS) },
                onOpenCard = { nav.navigate(CardDetailRoute(it)) },
                // 설정은 인맥 탭 첫 화면이다. 바로 뒤에 있으면 돌아가고, 없으면 인맥 탭으로 옮긴다
                onSettings = { if (!nav.popBackStack<RelationHomeRoute>(inclusive = false)) nav.openTab(AppTab.RELATIONS) },
            )
        }
        composable<ShareToCardRoute> { entry ->
            val text = incoming
            if (text == null) {
                // 이미 처리한 글이면 목록으로 돌아간다. 이 화면이 맨 위일 때만 닫는다(방금 연 명함 화면을 닫지 않게)
                LaunchedEffect(Unit) { if (nav.currentBackStackEntry?.id == entry.id) nav.popBackStack() }
            } else {
                ShareToCardScreen(
                    text = text,
                    viewModel = viewModel { CardListViewModel(repository) },
                    onPick = { cardId ->
                        handoff.put(cardId, text)
                        nav.navigate(CardDetailRoute(cardId)) { popUpTo<CardListRoute>() }
                        onIncomingPicked()
                    },
                    onCancel = {
                        if (nav.currentBackStackEntry?.id == entry.id) nav.popBackStack()
                        onIncomingCancelled()
                    },
                )
            }
        }
        composable<NoticeRoute> {
            NoticeScreen(
                viewModel = viewModel { NoticeViewModel(repository, RelationNoticeBridge(app.relationRepository)) },
                onBack = { nav.popBackStack() },
            )
        }
        composable<CardDetailRoute> { entry ->
            val route = entry.toRoute<CardDetailRoute>()
            val id = route.id
            CardDetailScreen(
                viewModel = viewModel {
                    CardDetailViewModel(
                        id, repository, askMerge = route.askMerge,
                        incomingNote = handoff.take(id), savedState = createSavedStateHandle(),
                    )
                },
                onBack = { nav.popBackStack() },
                onEdit = { nav.navigate(CardEditRoute(id)) },
                onMerge = { otherId -> nav.navigate(CardMergeRoute(id, otherId)) },
                photos = app.cardPhotos,
                extraContent = {
                    CardRelationSection(
                        viewModel = viewModel(key = "relations-$id") { CardRelationViewModel(id, app.relationRepository, repository) },
                    )
                    CardMeetingsSection(
                        viewModel = viewModel(key = "meetings-$id") { MeetingListViewModel(id, app.meetingRepository, repository) },
                        onOpen = { nav.navigate(MeetingEditRoute(id = it)) },
                        onAdd = { nav.navigate(MeetingEditRoute(cardId = id)) },
                    )
                },
            )
        }
        composable<CardMergeRoute> { entry ->
            val route = entry.toRoute<CardMergeRoute>()
            CardMergeScreen(
                viewModel = viewModel { CardMergeViewModel(route.firstId, route.secondId, repository, createSavedStateHandle()) },
                onBack = { nav.popBackStack() },
                // 합친 명함 상세 화면으로 간다. 지워진 명함의 상세 화면이 뒤에 남지 않게 목록까지 비운다
                onMerged = { mergedId -> nav.navigate(CardDetailRoute(mergedId)) { popUpTo<CardListRoute>() } },
                onGone = { nav.popBackStack<CardListRoute>(inclusive = false) },
            )
        }
        composable<CardEditRoute> { entry ->
            val id = entry.toRoute<CardEditRoute>().id
            CardEditScreen(
                viewModel = viewModel {
                    CardEditViewModel(
                        id, repository, createSavedStateHandle(), scanner = app.cardScanner, imageReader = app.scanImageReader,
                    )
                },
                isNew = id == null,
                onBack = { nav.popBackStack() },
                // 새 명함은 저장 뒤 상세 화면으로, 수정은 앞의 상세 화면으로 돌아간다
                onSaved = { savedId ->
                    if (id == null) {
                        nav.navigate(CardDetailRoute(savedId, askMerge = true)) { popUpTo<CardListRoute>() }
                    } else {
                        nav.popBackStack()
                    }
                },
            )
        }
        composable<MeetingListRoute> {
            MeetingListScreen(
                viewModel = viewModel { MeetingListViewModel(null, app.meetingRepository, repository) },
                onBack = null,
                onOpen = { nav.navigate(MeetingEditRoute(id = it)) },
                onAdd = { nav.navigate(MeetingEditRoute()) },
            )
        }
        composable<MeetingEditRoute> { entry ->
            val route = entry.toRoute<MeetingEditRoute>()
            MeetingEditScreen(
                viewModel = viewModel {
                    MeetingEditViewModel(
                        route.id, route.cardId, app.meetingRepository, repository, app.meetingCalendar, app.calendarLinks,
                        createSavedStateHandle(),
                    )
                },
                onBack = { nav.popBackStack() },
                onDone = { nav.popBackStack() },
                // 새 회의도 저장한 직후 회의 번호가 생기면 바로 녹음 칸을 보여 준다
                recordingSection = { meetingId, summary, setSummary ->
                    RecordingSection(
                        viewModel(key = "recording-$meetingId") {
                            RecordingViewModel(meetingId, app.recordingRepository, app.audioRecorder, app.recordingUploads)
                        },
                        summary,
                        setSummary,
                    )
                },
            )
        }
        composable<SettingsRoute> { entry ->
            // 내보내기는 명함 목록 화면과 같은 상태를 쓴다. 인터넷이 없을 때 그 화면이 들고 있던 목록으로 만들기 위해서다.
            // 설정은 명함 목록에서만 들어오므로 목록 화면이 아래에 있다. 없으면(예상 밖) 따로 만든다
            val listEntry = remember(entry) { runCatching { nav.getBackStackEntry<CardListRoute>() }.getOrNull() }
            val cards = if (listEntry != null) {
                viewModel(listEntry) { CardListViewModel(repository) }
            } else {
                viewModel { CardListViewModel(repository) }
            }
            var showExport by rememberSaveable { mutableStateOf(false) }
            val snackbar = remember { SnackbarHostState() }
            CardExportHost(cards, showExport, onDismiss = { showExport = false }, snackbar = snackbar)
            SettingsScreen(
                themeMode = app.themeModes.mode.collectAsStateWithLifecycle().value,
                onThemeMode = app.themeModes::set,
                onExport = { showExport = true },
                onAccount = { nav.navigate(AccountRoute) },
                onBack = { nav.popBackStack() },
                snackbar = snackbar,
            )
        }
        // 계정(로그아웃) 화면. [설정] 화면에서 들어간다
        composable<AccountRoute> {
            AccountScreen(viewModel = viewModel { accountViewModel() }, onBack = { nav.popBackStack() })
        }
    }
    }
}

/** 명함 고르기 화면에서 명함 화면으로 받은 글을 한 번만 넘기는 상자. 명함 화면 상태가 만들어질 때 꺼내 간다. */
private class NoteHandoff {
    private var cardId: String? = null
    private var text: String? = null

    fun put(cardId: String, text: String) {
        this.cardId = cardId
        this.text = text
    }

    fun take(cardId: String): String? {
        if (this.cardId != cardId) return null
        return text.also { this.cardId = null; this.text = null }
    }
}
