package dev.namecard.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.createSavedStateHandle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.toRoute
import dev.namecard.app.accounts.ui.AccountScreen
import dev.namecard.app.accounts.ui.AccountViewModel
import dev.namecard.app.accounts.ui.LoginScreen
import dev.namecard.app.accounts.ui.LoginViewModel
import dev.namecard.app.calendar.ui.CalendarExperimentScreen
import dev.namecard.app.cards.domain.CardRepository
import dev.namecard.app.cards.ui.CardDetailScreen
import dev.namecard.app.cards.ui.CardDetailViewModel
import dev.namecard.app.cards.ui.CardEditScreen
import dev.namecard.app.cards.ui.CardEditViewModel
import dev.namecard.app.cards.ui.CardListScreen
import dev.namecard.app.cards.ui.CardListViewModel
import dev.namecard.app.cards.ui.CardMergeScreen
import dev.namecard.app.cards.ui.CardMergeViewModel
import kotlinx.serialization.Serializable

// 앱 공통: 진입 화면과 기능 사이 화면 이동. 각 기능의 화면은 기능 패키지(accounts/, cards/, calendar/)에 있다.
// 로그인하지 않았으면 로그인 화면만 보이고, 로그인하면 명함 목록부터 보인다.

@Serializable private data object CardListRoute
// askMerge: 새 명함을 저장한 직후면 true. 같은 사람으로 보이는 명함이 있으면 합칠지 묻는다
@Serializable private data class CardDetailRoute(val id: String, val askMerge: Boolean = false)
@Serializable private data class CardEditRoute(val id: String? = null) // id가 없으면 새 명함
// 두 명함 비교·합치기. firstId: 보던 명함, secondId: 고른 후보
@Serializable private data class CardMergeRoute(val firstId: String, val secondId: String)
@Serializable private data object CalendarExperimentRoute
@Serializable private data object AccountRoute

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val app = application as NamecardApplication
        val googleSource = app.googleSignIn.sourceFor(this)
        setContent {
            // 기기의 어두운 모드에 맞춰 색을 바꾼다. 상태 표시줄 아이콘 색과 화면 색이 어긋나지 않게 하기 위해서다.
            val colors = if (isSystemInDarkTheme()) darkColorScheme() else lightColorScheme()
            MaterialTheme(colorScheme = colors) {
                val session by app.sessionHolder.session.collectAsStateWithLifecycle()
                if (session == null) {
                    LoginScreen(viewModel { LoginViewModel(app.authApi, app.sessionHolder) }, googleSource)
                } else {
                    AppNavigation(app.cardRepository) {
                        AccountViewModel(app.authApi, app.sessionHolder, app.googleSignIn::clearState, app.appScope)
                    }
                }
            }
        }
    }
}

@Composable
private fun AppNavigation(repository: CardRepository, accountViewModel: () -> AccountViewModel) {
    val nav = rememberNavController()
    NavHost(nav, startDestination = CardListRoute) {
        composable<CardListRoute> {
            CardListScreen(
                viewModel = viewModel { CardListViewModel(repository) },
                onOpen = { nav.navigate(CardDetailRoute(it)) },
                onAdd = { nav.navigate(CardEditRoute()) },
                onCalendarExperiment = { nav.navigate(CalendarExperimentRoute) },
                onAccount = { nav.navigate(AccountRoute) },
            )
        }
        composable<CardDetailRoute> { entry ->
            val route = entry.toRoute<CardDetailRoute>()
            val id = route.id
            CardDetailScreen(
                viewModel = viewModel { CardDetailViewModel(id, repository, askMerge = route.askMerge) },
                onBack = { nav.popBackStack() },
                onEdit = { nav.navigate(CardEditRoute(id)) },
                onMerge = { otherId -> nav.navigate(CardMergeRoute(id, otherId)) },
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
                viewModel = viewModel { CardEditViewModel(id, repository, createSavedStateHandle()) },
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
        composable<CalendarExperimentRoute> {
            CalendarExperiment(onBack = { nav.popBackStack() })
        }
        // 계정(로그아웃) 화면. 명함 목록 화면 위쪽 "계정" 버튼에서 들어간다
        composable<AccountRoute> {
            AccountScreen(viewModel = viewModel { accountViewModel() }, onBack = { nav.popBackStack() })
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CalendarExperiment(onBack: () -> Unit) {
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("캘린더 실험") },
                navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } },
            )
        },
    ) { padding ->
        CalendarExperimentScreen(modifier = Modifier.padding(padding))
    }
}
