package dev.namecard.app.experiment.nfc

import android.app.PendingIntent
import android.content.Intent
import android.net.Uri
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import dev.namecard.app.BuildConfig
import dev.namecard.app.NamecardApplication
import dev.namecard.app.exchange.data.NfcProbe
import dev.namecard.app.exchange.data.NfcReading
import dev.namecard.app.exchange.data.NfcShare
import dev.namecard.app.exchange.data.NfcState
import dev.namecard.app.exchange.data.nfcDebugLog
import dev.namecard.app.exchange.data.nfcState
import dev.namecard.app.exchange.data.readNfcUriOnce
import dev.namecard.app.exchange.domain.ExchangeError
import dev.namecard.app.exchange.domain.WebCardLink
import dev.namecard.app.shared.ui.NamecardTheme
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.atomic.AtomicInteger

// 표현 계층(개발 빌드 전용 실험 화면): 두 폰이 같은 이 화면을 띄우고 맞대면, 각 폰이 읽는 쪽과 카드 쪽을 무작위 간격으로
// 번갈아 맡다가 맞물리는 순간 서로의 웹 명함 주소를 주고받는다. 성공률과 걸린 시간을 재려는 화면이라, 결과가 나와도
// 미리보기로 넘어가지 않고 한 줄 기록을 쌓은 뒤 잠시(COOLDOWN_MS) 쉬었다가 다음 시도를 시작한다.
// 순서와 시도의 끝(무작위 간격, 성공, 닿은 뒤 시간 초과 실패)은 도메인 NfcAlternation, 기록 형식은 NfcExperimentLog가 맡는다.
//
// 시스템 "비어있는 태그" 창 막기: 화면이 앞에 있는 동안 앞 화면 태그 가로채기(foreground dispatch)를 켜 둔다. 읽기 모드를 끈
// 틈에 폰 기본 읽기가 상대 폰을 찾으면 시스템 창 대신 이 화면의 onNewIntent가 받는다. 이 기능은 태그를 어느 앱에 넘길지만
// 정하고 카드 흉내는 끄지 않는다(카드 흉내를 끄는 것은 읽기 모드뿐). 그래서 끈 틈에도 상대는 이 폰을 카드로 읽을 수 있다.
// 가로챈 태그는 시도 중일 때만 읽어 보고(셋째 길), 쉬는 동안이나 화면이 가려진 뒤에는 무시한다.
class NfcExperimentActivity : ComponentActivity() {
    private sealed interface Event {
        val at: Long

        data class Touch(val path: NfcExperimentPath, override val at: Long) : Event

        data class Found(val path: NfcExperimentPath, val uri: String, val bothWays: Boolean, override val at: Long) : Event

        data object ReadDone : Event {
            override val at = 0L
        }
    }

    private data class Row(
        val attempt: Int,
        val path: NfcExperimentPath?, // null이면 실패
        val sinceContactMs: Long,
        val switches: Int,
        val bothWays: Boolean,
    )

    private val apiBase = BuildConfig.API_BASE_URL

    // NFC 처리 스레드가 넣고 시도 반복이 꺼낸다
    private val events = Channel<Event>(Channel.UNLIMITED)

    // 시도 중일 때만 참. 쉬는 동안, 화면이 가려진 뒤에는 거짓이라 상대 주소를 받지도 내 주소를 보내지도 않는다
    @Volatile private var trialActive = false

    @Volatile private var resumed = false

    @Volatile private var attempt = 0

    @Volatile private var ownLink: String? = null

    // 지금 스레드가 가로챈 태그를 읽는 중인지(읽기 결과의 길을 가로챔과 읽기 모드로 나누기 위해)
    private val dispatchRead = ThreadLocal<Boolean>()

    // 지금 스레드의 읽기가 시작된 시도 번호. 앞 시도에서 시작해 늦게 끝난 읽기를 다음 시도의 결과로 세지 않기 위해
    private val readAttempt = ThreadLocal<Int>()

    // 읽기 모드로 상대를 읽는 중인 수. 읽는 도중에는 읽는 쪽 구간을 끝내지 않는다(놓으면 연결이 끊기거나 내 주소를 안 보냄)
    private val readsInFlight = AtomicInteger(0)

    // 화면 상태
    private var loaded by mutableStateOf(false)
    private var status by mutableStateOf(NfcState.MISSING)
    private var role by mutableStateOf<NfcRole?>(null)
    private var cooling by mutableStateOf(false)
    private var lastPeerUri by mutableStateOf<String?>(null)
    private val rows = mutableStateListOf<Row>()

    // 읽은 상대 주소가 이 앱 서버의 웹 명함이고 지금 시도 중일 때만 내 주소를 보낸다(NFC로 받기와 같은 규칙에 시도 중 조건을 더함)
    private val ownFor: (String) -> String? = { theirs ->
        ownLink.takeIf { trialActive && resumed && WebCardLink.tokenOf(theirs, apiBase) != null }
    }

    private val probe = object : NfcProbe.Listener {
        override fun cardTouched() {
            if (trialActive) events.trySend(Event.Touch(NfcExperimentPath.CARD, SystemClock.elapsedRealtime()))
        }

        override fun readStarted() {
            readAttempt.set(attempt)
            if (dispatchRead.get() != true) readsInFlight.incrementAndGet()
            // 접촉 시각은 읽기를 시작한 때(상대를 찾은 직후)로 잡는다
            if (trialActive) events.trySend(Event.Touch(pathHere(), SystemClock.elapsedRealtime()))
        }

        override fun readFinished(uri: String?, sent: Boolean) {
            if (dispatchRead.get() != true) readsInFlight.updateAndGet { maxOf(0, it - 1) }
            val startedIn = readAttempt.get()
            readAttempt.remove()
            if (!trialActive || startedIn != attempt) return
            if (uri != null) events.trySend(Event.Found(pathHere(), uri, sent, SystemClock.elapsedRealtime()))
            else events.trySend(Event.ReadDone) // 읽기 실패: 미뤄 둔 구간 전환을 깨운다
        }

        private fun pathHere() = if (dispatchRead.get() == true) NfcExperimentPath.DISPATCH else NfcExperimentPath.READ
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { NamecardTheme { ExperimentScreen() } }
        val app = application as NamecardApplication
        lifecycleScope.launch {
            ownLink = try {
                app.exchangeRepository.myCard()?.let { WebCardLink.build(apiBase, it.linkToken) }
            } catch (e: ExchangeError) {
                null
            }
            loaded = true
            // 화면이 앞에 있는 동안만 시도를 돌린다. 가려지면 읽기 모드 잡기와 카드 응답 주소를 모두 놓는다
            repeatOnLifecycle(Lifecycle.State.RESUMED) {
                status = nfcState(this@NfcExperimentActivity)
                val own = ownLink
                if (status == NfcState.ON && own != null) runTrials(own)
            }
        }
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        NfcProbe.listener = probe
        val adapter = NfcAdapter.getDefaultAdapter(this) ?: return
        // 시스템이 태그를 채워 넣으므로 바꿀 수 있는 PendingIntent여야 한다. SINGLE_TOP이라 이 화면의 onNewIntent가 받는다
        val intent = Intent(this, javaClass).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0
        adapter.enableForegroundDispatch(this, PendingIntent.getActivity(this, 0, intent, flags), null, null)
    }

    override fun onPause() {
        resumed = false
        trialActive = false
        if (NfcProbe.listener === probe) NfcProbe.listener = null
        NfcAdapter.getDefaultAdapter(this)?.disableForegroundDispatch(this)
        super.onPause()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val tag = tagOf(intent) ?: return
        if (!trialActive) return // 쉬는 동안 가로챈 태그: 시스템 창만 막고 읽지 않는다
        nfcDebugLog(NfcExperimentLog.dispatched(attempt))
        Thread {
            dispatchRead.set(true)
            readNfcUriOnce(tag, ownFor) // 결과는 probe.readFinished로 온다
        }.start()
    }

    private fun tagOf(intent: Intent): Tag? {
        val action = intent.action
        if (action != NfcAdapter.ACTION_TAG_DISCOVERED && action != NfcAdapter.ACTION_TECH_DISCOVERED && action != NfcAdapter.ACTION_NDEF_DISCOVERED) {
            return null
        }
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableExtra(NfcAdapter.EXTRA_TAG, Tag::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent.getParcelableExtra(NfcAdapter.EXTRA_TAG)
        }
    }

    /** 화면이 앞에 있는 동안 시도를 되풀이한다. 화면이 가려지면 취소되고 finally에서 모두 놓는다. 메인 스레드에서 돈다. */
    private suspend fun runTrials(own: String) = coroutineScope {
        val myToken = WebCardLink.tokenOf(own, apiBase)
        val alternation = NfcAlternation()
        var hold: NfcReading.Hold? = null
        // 카드 길: 상대가 이 폰을 읽은 뒤 보낸 자기 주소. 상대는 내 주소를 읽은 뒤에만 보내므로 양쪽 모두 받은 것이다
        val peers = launch {
            NfcShare.peerUris.collect {
                if (trialActive) events.trySend(Event.Found(NfcExperimentPath.CARD, it, true, SystemClock.elapsedRealtime()))
            }
        }
        try {
            while (isActive) {
                attempt++
                alternation.restart()
                readsInFlight.set(0) // 화면이 가려져 끝 알림을 못 받은 읽기가 남지 않게
                while (events.tryReceive().isSuccess) Unit // 쉬는 동안 남은 것(같은 접촉의 중복)은 버린다
                NfcShare.uri = own
                trialActive = true
                cooling = false
                nfcDebugLog(NfcExperimentLog.started(attempt))
                trial@ while (true) {
                    val phase = alternation.next() ?: break
                    role = phase.role
                    if (phase.role == NfcRole.READER) {
                        // 결과는 probe.readFinished로 받으므로 onUri는 읽기만 하게 하는 빈 함수
                        if (hold == null) hold = NfcReading.hold(this@NfcExperimentActivity, ownUri = ownFor) { }
                    } else {
                        hold?.let(NfcReading::release)
                        hold = null
                    }
                    val phaseEnd = SystemClock.elapsedRealtime() + phase.durationMs
                    while (true) {
                        val now = SystemClock.elapsedRealtime()
                        if (alternation.expired(now)) {
                            alternation.fail()
                            val ms = alternation.sinceContact(now) ?: 0
                            rows.add(0, Row(attempt, null, ms, alternation.switches, false))
                            nfcDebugLog(NfcExperimentLog.failure(attempt, ms, alternation.switches))
                            break@trial
                        }
                        var phaseLeft = phaseEnd - now
                        if (phaseLeft <= 0) {
                            // 읽는 쪽 구간이 끝났어도 읽는 중이면 끝날 때까지 미룬다(시간 초과는 위에서 따로 본다)
                            if (phase.role == NfcRole.READER && readsInFlight.get() > 0) phaseLeft = READ_WAIT_MS else break
                        }
                        val wait = minOf(phaseLeft, alternation.untilExpiry(now) ?: Long.MAX_VALUE).coerceAtLeast(1)
                        when (val event = withTimeoutOrNull(wait) { events.receive() } ?: continue) {
                            is Event.Touch -> if (alternation.touched(event.at)) {
                                nfcDebugLog(NfcExperimentLog.touched(attempt, event.path))
                            }
                            Event.ReadDone -> Unit
                            is Event.Found -> {
                                val token = WebCardLink.tokenOf(event.uri, apiBase)
                                if (token != null && token != myToken && alternation.succeed(event.at)) {
                                    val ms = alternation.sinceContact(event.at) ?: 0
                                    rows.add(0, Row(attempt, event.path, ms, alternation.switches, event.bothWays))
                                    lastPeerUri = event.uri
                                    nfcDebugLog(NfcExperimentLog.success(attempt, event.path, ms, alternation.switches, event.bothWays))
                                    break@trial
                                }
                            }
                        }
                    }
                }
                // 결과가 나옴: 카드 응답과 읽기를 멈추고 잠시 쉰다(그사이 폰을 뗀다)
                trialActive = false
                hold?.let(NfcReading::release)
                hold = null
                NfcShare.uri = null
                role = null
                cooling = true
                delay(COOLDOWN_MS)
            }
        } finally {
            trialActive = false
            peers.cancel()
            hold?.let(NfcReading::release)
            NfcShare.uri = null
            role = null
            cooling = false
        }
    }

    @OptIn(ExperimentalMaterial3Api::class)
    @Composable
    private fun ExperimentScreen() {
        Scaffold(
            topBar = {
                TopAppBar(title = { Text("NFC 교환 (실험)") }, navigationIcon = { TextButton(onClick = ::finish) { Text("뒤로") } })
            },
        ) { padding ->
            Column(
                Modifier.padding(padding).padding(16.dp).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                when {
                    !loaded -> Text("내 명함을 불러오는 중입니다…")
                    status == NfcState.MISSING -> Text("이 폰에는 NFC가 없습니다.")
                    status == NfcState.OFF -> Text("NFC가 꺼져 있습니다. 폰 설정에서 NFC를 켜고 돌아와 주세요.")
                    ownLink == null -> Text("내 명함을 먼저 저장해야 실험할 수 있습니다.")
                    else -> {
                        Text(
                            "두 폰 모두 이 화면을 연 뒤, 뒤를 맞댔다 떼기를 반복해 주세요. NFC가 닿음을 알아챈 맞댐마다 성공이나 실패가 " +
                                "한 줄씩 쌓입니다. 닿음을 아예 못 알아챈 맞댐은 줄이 생기지 않으니, 맞댄 횟수는 따로 세어 주세요.",
                        )
                        Text(
                            when {
                                cooling -> "지금: 잠시 멈춤(폰을 떼어 주세요)"
                                role == NfcRole.READER -> "지금: 읽는 쪽"
                                role == NfcRole.CARD -> "지금: 카드 쪽"
                                else -> "지금: 준비 중"
                            },
                            style = MaterialTheme.typography.titleMedium,
                        )
                    }
                }
                val successes = rows.count { it.path != null }
                Text(
                    "성공 ${successes}번(양쪽 ${rows.count { it.bothWays }}번), 실패 ${rows.size - successes}번",
                    style = MaterialTheme.typography.titleMedium,
                )
                OutlinedButton(onClick = ::openLastPreview, enabled = lastPeerUri != null, modifier = Modifier.fillMaxWidth()) {
                    Text("마지막 상대 미리보기 열기")
                }
                TextButton(onClick = { rows.clear() }) { Text("화면 기록 지우기") }
                rows.take(30).forEach {
                    val line = if (it.path == null) {
                        "시도 ${it.attempt}: 실패, 닿은 뒤 ${it.sinceContactMs}ms, 역할 바뀜 ${it.switches}번"
                    } else {
                        "시도 ${it.attempt}: ${it.path.label}, 닿은 뒤 ${it.sinceContactMs}ms, 역할 바뀜 ${it.switches}번, 양쪽 ${if (it.bothWays) "받음" else "한쪽만"}"
                    }
                    Text(line, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }

    /** 앱 본 화면에 웹 명함 주소로 열린 것처럼 넘겨 미리보기를 연다(실험 화면은 닫힌다). */
    private fun openLastPreview() {
        val uri = lastPeerUri ?: return
        startActivity(
            Intent(Intent.ACTION_VIEW, Uri.parse(uri))
                .setClassName(this, "dev.namecard.app.MainActivity")
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
        )
    }

    private companion object {
        const val COOLDOWN_MS = 2000L
        const val READ_WAIT_MS = 50L
    }
}
