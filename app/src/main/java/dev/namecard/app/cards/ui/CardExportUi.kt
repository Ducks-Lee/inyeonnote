package dev.namecard.app.cards.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import android.content.ActivityNotFoundException
import android.net.Uri
import dev.namecard.app.cards.data.ExportFailed
import dev.namecard.app.cards.data.ExportFileStore
import dev.namecard.app.shared.findActivity
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import dev.namecard.app.cards.domain.ExportFormat

// 화면 계층: 명함 파일 내보내기 창과, 만든 파일을 저장하거나 다른 앱으로 보내는 처리

/**
 * 내보내기 전체(형식 고르는 창, 저장·보내기, 결과 안내)를 한 번에 붙인다. [설정] 화면이 쓴다.
 * show: 형식 고르는 창을 띄울지. 파일이 준비되거나 결과가 나오면 onDismiss로 닫고, 결과는 snackbar로 알린다.
 * viewModel은 명함 목록 화면과 같은 것을 넘긴다. 인터넷이 없을 때 그 화면이 들고 있던 목록으로 만들기 위해서다.
 */
@Composable
fun CardExportHost(viewModel: CardListViewModel, show: Boolean, onDismiss: () -> Unit, snackbar: SnackbarHostState) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    ExportEffects(state.export, viewModel)
    // 화면을 떠나면 아직 시작하지 않은 내보내기를 버린다. 화면을 돌려 다시 그릴 때는 이어서 한다
    val activity = LocalContext.current.findActivity()
    DisposableEffect(viewModel) {
        onDispose { if (activity?.isChangingConfigurations != true) viewModel.abandonExport() }
    }
    LaunchedEffect(state.export.ready, state.export.message) {
        if (state.export.ready != null || state.export.message != null) onDismiss()
        state.export.message?.let {
            snackbar.showSnackbar(it)
            viewModel.exportMessageShown()
        }
    }
    if (show) {
        ExportDialog(preparing = state.export.preparing, onDismiss = onDismiss, onExport = viewModel::prepareExport)
    }
}

/**
 * 내보내기 상태에 따라 저장 위치 고르기 화면이나 공유 창을 띄운다.
 * 파일이 준비되면 한 번만 띄우고 ViewModel에 결과를 알린다.
 */
@Composable
fun ExportEffects(state: ExportState, viewModel: CardListViewModel) {
    val context = LocalContext.current
    val store = remember(context) { ExportFileStore(context.applicationContext) }

    // 저장 위치 고르기 화면에서 돌아오면, 띄우기 전에 앱 전용 폴더에 써 둔 파일을 고른 곳에 쓴다.
    // 그사이 앱이 종료됐다가 다시 열려도 써 둔 파일은 남아 있다
    fun onPicked(uri: Uri?) {
        if (uri == null) {
            store.clearPending()
            viewModel.exportHandled(null) // 저장 취소
            return
        }
        viewModel.finishExportInBackground {
            try {
                "명함 ${store.writePendingTo(uri).count}장을 내보냈습니다."
            } catch (e: ExportFailed) {
                val left = if (e.partialLeft) " 고른 위치에 빈 파일이 남았을 수 있습니다." else ""
                "파일을 쓰지 못했습니다. 저장 공간을 확인해 주세요. (${e.message})$left"
            }
        }
    }

    val saveCsv = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument(ExportFormat.CSV.mimeType), ::onPicked)
    val saveVcf = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument(ExportFormat.VCF.mimeType), ::onPicked)

    val ready = state.ready
    // 열쇠는 준비된 파일 하나만 둔다. 아래에서 exportLaunched()로 launched가 바뀌는데,
    // launched까지 열쇠에 넣으면 그 순간 이 작업이 스스로 취소되어 저장 화면과 공유 창이 뜨지 않는다
    LaunchedEffect(ready) {
        if (ready == null || state.launched) return@LaunchedEffect
        when (state.action) {
            ExportAction.SAVE -> {
                viewModel.exportLaunched()
                try {
                    withContext(Dispatchers.IO) { store.stagePending(ready) }
                    when (ready.format) {
                        ExportFormat.CSV -> saveCsv.launch(ready.fileName)
                        ExportFormat.VCF -> saveVcf.launch(ready.fileName)
                    }
                } catch (e: ActivityNotFoundException) {
                    store.clearPending()
                    viewModel.exportHandled("파일을 저장할 위치를 고르는 앱이 없습니다. \"다른 앱으로 보내기\"를 써 주세요.")
                } catch (e: IOException) {
                    viewModel.exportHandled("파일을 만들지 못했습니다. 저장 공간을 확인해 주세요. (${e.message})")
                }
            }
            ExportAction.SHARE -> {
                viewModel.exportLaunched()
                val message = try {
                    val intent = withContext(Dispatchers.IO) { store.shareIntent(ready) }
                    context.startActivity(intent)
                    "명함 ${ready.count}장을 보낼 앱을 고르세요."
                } catch (e: CancellationException) {
                    throw e // 화면을 떠나 취소된 것은 실패 안내로 바꾸지 않는다
                } catch (e: Exception) {
                    "파일을 보내지 못했습니다. (${e.message})"
                }
                viewModel.exportHandled(message)
            }
        }
    }
}

/** 형식과 메모 포함 여부를 고르는 창. */
@Composable
fun ExportDialog(
    preparing: Boolean,
    onDismiss: () -> Unit,
    onExport: (ExportFormat, Boolean, ExportAction) -> Unit,
) {
    var format by rememberSaveable { mutableStateOf(ExportFormat.CSV) }
    // 메모는 기본으로 넣지 않는다
    var includeNotes by rememberSaveable { mutableStateOf(false) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("명함 내보내기") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                FormatOption("엑셀용 표 (CSV)", format == ExportFormat.CSV) { format = ExportFormat.CSV }
                FormatOption("연락처 파일 (VCF)", format == ExportFormat.VCF) { format = ExportFormat.VCF }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("메모 포함", Modifier.weight(1f))
                    Switch(checked = includeNotes, onCheckedChange = { includeNotes = it })
                }
                if (includeNotes) {
                    Text(
                        "이 파일을 다른 사람에게 보내면 메모도 함께 보입니다.",
                        color = MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
                if (format == ExportFormat.CSV) {
                    Text(
                        "엑셀에서 바로 열면 전화번호 맨 앞의 0이 사라질 수 있습니다. " +
                            "엑셀의 [데이터] > [텍스트/CSV에서]로 가져오면서 전화번호 열을 \"텍스트\"로 지정하면 0이 지켜집니다.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
                Text(
                    "내보낸 파일은 앱 밖으로 나간 사본이라, 나중에 앱에서 명함을 지우거나 계정을 지워도 함께 지워지지 않습니다.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        },
        confirmButton = {
            TextButton(enabled = !preparing, onClick = { onExport(format, includeNotes, ExportAction.SAVE) }) {
                Text(if (preparing) "만드는 중…" else "파일로 저장")
            }
        },
        dismissButton = {
            Row {
                TextButton(enabled = !preparing, onClick = { onExport(format, includeNotes, ExportAction.SHARE) }) {
                    Text("다른 앱으로 보내기")
                }
                TextButton(onClick = onDismiss) { Text("닫기") }
            }
        },
    )
}

@Composable
private fun FormatOption(label: String, selected: Boolean, onSelect: () -> Unit) {
    Row(Modifier.selectable(selected = selected, onClick = onSelect), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected = selected, onClick = onSelect)
        Text(label)
    }
}
