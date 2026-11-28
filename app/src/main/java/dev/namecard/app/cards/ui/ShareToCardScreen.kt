package dev.namecard.app.cards.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle

// 화면 계층: 다른 앱에서 [보내기]로 넘긴 글을 어느 명함의 메모로 붙일지 고르는 화면.
// 명함을 고르면 그 명함 화면에서 메모 추가 창이 받은 글로 채워져 열리고, 저장은 사용자가 누른다.

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ShareToCardScreen(
    text: String,
    viewModel: CardListViewModel,
    onPick: (String) -> Unit,
    onCancel: () -> Unit,
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { viewModel.refresh() }
    BackHandler(onBack = onCancel)

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("메모로 붙일 명함 고르기") },
                navigationIcon = { TextButton(onClick = onCancel) { Text("취소") } },
            )
        },
    ) { padding ->
        LazyColumn(
            Modifier.padding(padding),
            contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 32.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer)) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("받은 글", style = MaterialTheme.typography.labelMedium)
                        Text(text, maxLines = 6, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
            item {
                OutlinedTextField(
                    value = state.query,
                    onValueChange = viewModel::changeQuery,
                    label = { Text("이름, 회사, 전화번호로 찾기") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            when {
                state.loading && state.cards.isEmpty() -> item { CircularProgressIndicator() }
                state.error != null && state.cards.isEmpty() -> item {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("명함을 불러오지 못했습니다: ${state.error}", color = MaterialTheme.colorScheme.error)
                        Button(onClick = viewModel::refresh) { Text("다시 시도") }
                    }
                }
                state.cards.isEmpty() -> item { Text("등록된 명함이 없습니다. 먼저 명함을 추가해 주세요.") }
                state.visibleCards.isEmpty() -> item { Text("찾는 명함이 없습니다.") }
                else -> items(state.visibleCards, key = { it.id }) { card ->
                    Card(Modifier.fillMaxWidth().clickable { onPick(card.id) }) {
                        Column(Modifier.padding(16.dp)) {
                            Text(card.fields.displayName, style = MaterialTheme.typography.titleMedium)
                            val sub = listOf(card.fields.company, card.fields.title)
                                .filter { it.isNotBlank() && it != card.fields.displayName }
                                .joinToString(" · ")
                            if (sub.isNotEmpty()) Text(sub, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
            }
        }
    }
}
