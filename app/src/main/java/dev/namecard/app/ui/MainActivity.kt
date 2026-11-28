package dev.namecard.app.ui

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
import androidx.compose.ui.Modifier
import androidx.lifecycle.createSavedStateHandle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.toRoute
import dev.namecard.app.NamecardApplication
import dev.namecard.app.domain.CardRepository
import kotlinx.serialization.Serializable

// 화면 계층: 앱의 진입 화면과 화면 이동

@Serializable private data object CardListRoute
@Serializable private data class CardDetailRoute(val id: String)
@Serializable private data class CardEditRoute(val id: String? = null) // id가 없으면 새 명함
@Serializable private data object CalendarExperimentRoute

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val repository = (application as NamecardApplication).cardRepository
        setContent {
            // 기기의 어두운 모드에 맞춰 색을 바꾼다. 상태 표시줄 아이콘 색과 화면 색이 어긋나지 않게 하기 위해서다.
            val colors = if (isSystemInDarkTheme()) darkColorScheme() else lightColorScheme()
            MaterialTheme(colorScheme = colors) { AppNavigation(repository) }
        }
    }
}

@Composable
private fun AppNavigation(repository: CardRepository) {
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
        composable<CalendarExperimentRoute> { CalendarExperiment(onBack = { nav.popBackStack() }) }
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
