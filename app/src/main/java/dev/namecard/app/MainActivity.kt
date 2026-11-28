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
import kotlinx.serialization.Serializable

// 앱 공통: 진입 화면과 기능 사이 화면 이동. 각 기능의 화면은 기능 패키지(accounts/, cards/, calendar/)에 있다.
// 로그인하지 않았으면 로그인 화면만 보이고, 로그인하면 명함 목록부터 보인다.

@Serializable private data object CardListRoute
@Serializable private data class CardDetailRoute(val id: String)
@Serializable private data class CardEditRoute(val id: String? = null) // id가 없으면 새 명함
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
            )
        }
        composable<CardDetailRoute> { entry ->
            val id = entry.toRoute<CardDetailRoute>().id
            CardDetailScreen(
                viewModel = viewModel { CardDetailViewModel(id, repository) },
                onBack = { nav.popBackStack() },
                onEdit = { nav.navigate(CardEditRoute(id)) },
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
                        nav.navigate(CardDetailRoute(savedId)) { popUpTo<CardListRoute>() }
                    } else {
                        nav.popBackStack()
                    }
                },
            )
        }
        composable<CalendarExperimentRoute> {
            CalendarExperiment(onBack = { nav.popBackStack() }, onAccount = { nav.navigate(AccountRoute) })
        }
        // 계정(로그아웃) 화면. 임시로 캘린더 실험 화면 위쪽 "계정" 버튼에서 들어간다.
        // 명함 목록 화면에 버튼을 두는 일은 그 화면을 고치는 작업과 겹치지 않게 따로 한다
        composable<AccountRoute> {
            AccountScreen(viewModel = viewModel { accountViewModel() }, onBack = { nav.popBackStack() })
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CalendarExperiment(onBack: () -> Unit, onAccount: () -> Unit) {
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("캘린더 실험") },
                navigationIcon = { TextButton(onClick = onBack) { Text("뒤로") } },
                actions = { TextButton(onClick = onAccount) { Text("계정") } },
            )
        },
    ) { padding ->
        CalendarExperimentScreen(modifier = Modifier.padding(padding))
    }
}
