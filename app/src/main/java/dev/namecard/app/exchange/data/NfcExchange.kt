package dev.namecard.app.exchange.data

import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.nfc.cardemulation.HostApduService
import android.nfc.tech.IsoDep
import android.os.Bundle
import android.os.SystemClock
import android.util.Log
import dev.namecard.app.BuildConfig
import dev.namecard.app.exchange.domain.NDEF_AID
import dev.namecard.app.exchange.domain.NdefUri
import dev.namecard.app.exchange.domain.SW_NOT_FOUND
import dev.namecard.app.exchange.domain.Type4TagEmulator
import dev.namecard.app.exchange.domain.Type4TagReader
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow

// 데이터 계층(안드로이드 NFC 연동): 폰을 맞대 웹 명함 주소를 넘기기.
// 보내는 폰: 내 명함 화면이 앞에 보이는 동안에만 NfcShare.uri에 주소를 두고, CardHceService가 태그처럼 답한다.
// 화면이 가려지면(홈 버튼 등) 주소를 지운다. 잠긴 폰은 답하지 않는다(res/xml/apdu_service.xml의 requireDeviceUnlock).
// 받는 폰: "NFC로 받기" 화면에서 읽기 모드로 읽는다(NfcReading). 앱이 앞에 있는 동안에는 내 명함 화면만 빼고
// 늘 읽기 모드를 잡아 두고, 받기 화면이 아니면 읽힌 태그를 무시한다.
// 읽기 모드에서는 그 폰의 카드 흉내가 꺼진다.
// 한 번 맞댈 때 서로 주고받기: 받는 폰은 읽은 뒤 자기 웹 명함 주소를 보내고(Hold.ownUri), 보내는 폰은 받은 주소를
// NfcShare.peerUris로 내 명함 화면에 넘긴다. 화면이 받고 있지 않으면(앞에 없으면) 버린다.

/** 지금 NFC로 내보낼 웹 명함 주소. 내 명함 화면이 보일 때만 값이 있다. */
object NfcShare {
    @Volatile
    var uri: String? = null

    // 맞댄 상대(받는 폰)가 보낸 그 사람의 웹 명함 주소. 쌓아 두지 않는다: 내 명함 화면이 앞에서 받고 있을 때만 전달된다
    private val peers = MutableSharedFlow<String>(extraBufferCapacity = 1, onBufferOverflow = BufferOverflow.DROP_OLDEST)
    val peerUris: SharedFlow<String> = peers.asSharedFlow()

    internal fun peerArrived(peerUri: String) {
        if (uri != null) peers.tryEmit(peerUri)
    }
}

/** NFC 태그 흉내 서비스. 주소가 없으면(내 명함 화면이 닫혀 있으면) 태그 앱이 없다고 답한다. */
class CardHceService : HostApduService() {
    private var emulator: Type4TagEmulator? = null
    private var servingUri: String? = null
    private var firstCommandAt = 0L
    private var commands = 0

    override fun processCommandApdu(commandApdu: ByteArray?, extras: Bundle?): ByteArray {
        if (commands++ == 0) {
            firstCommandAt = SystemClock.elapsedRealtime()
            NfcProbe.listener?.cardTouched()
        }
        val apdu = commandApdu ?: return SW_NOT_FOUND
        val uri = NfcShare.uri ?: return SW_NOT_FOUND
        if (emulator == null || servingUri != uri) {
            emulator = Type4TagEmulator(NdefUri.message(uri), NfcShare::peerArrived)
            servingUri = uri
        }
        return emulator!!.process(apdu)
    }

    override fun onDeactivated(reason: Int) {
        // 시험용 빌드에서만: 상대 폰이 첫 명령을 보낸 뒤 연결이 끊길 때까지 걸린 시간과 명령 수
        if (BuildConfig.DEBUG && commands > 0) {
            Log.d(NFC_LOG, "보내기 ${SystemClock.elapsedRealtime() - firstCommandAt}ms, 명령 ${commands}개, 주소 ${if (servingUri != null) "있음" else "없음"}")
        }
        commands = 0
        emulator = null
        servingUri = null
    }
}

/** 이 폰에 NFC가 있는지와 켜져 있는지. */
fun nfcState(context: Context): NfcState {
    val adapter = NfcAdapter.getDefaultAdapter(context) ?: return NfcState.MISSING
    return if (adapter.isEnabled) NfcState.ON else NfcState.OFF
}

enum class NfcState { MISSING, OFF, ON }

/** 이 폰이 NFC 카드 흉내(HCE)를 할 수 있는지. 못 하면 NFC로 줄 수 없고 받기만 된다. */
fun canSendByNfc(context: Context): Boolean =
    context.packageManager.hasSystemFeature(PackageManager.FEATURE_NFC_HOST_CARD_EMULATION)

/**
 * 읽기 모드를 여러 화면이 함께 잡는다. 메인 스레드에서만 부른다.
 * 화면(Activity)마다 잡은 쪽이 하나라도 있고 끄라는 쪽(pause)이 없을 때만 켠다.
 *
 * 왜 늘 잡아 두나: 읽기 모드가 꺼져 있으면 폰의 기본 태그 읽기가 맞댄 상대 폰을 읽는다. 상대 폰에 따라(예: 샤오미
 * POCO X6 Pro) 빈 태그가 읽혀 시스템 "비어있는 태그" 창이 뜬다. 그래서 앱이 앞에 있는 동안은 읽기 모드를 잡아 두고
 * (holdQuietly) 읽힌 태그는 무시한다. 내 명함 화면만 pause로 끈다. 읽기 모드에서는 이 폰의 카드 흉내가 꺼져
 * 상대가 내 명함을 읽을 수 없기 때문이다.
 */
object NfcReading {
    class Hold internal constructor(
        val activity: Activity,
        val onUri: ((String) -> Unit)?,
        internal val quiet: Boolean,
        // 상대 주소를 읽은 뒤, 그 주소를 받아 상대에게 보낼 내 웹 명함 주소를 돌려준다. 보내지 않을 때는 null
        // (상대 주소가 이 앱 서버의 명함이 아님, 내 전자명함이 없음). 이 쪽이 이미 놓았으면 부르지 않는다
        internal val ownUri: ((theirUri: String) -> String?)? = null,
    )
    class Pause internal constructor(val activity: Activity)

    private val holds = ArrayList<Hold>()
    private val pauses = ArrayList<Pause>()
    private val enabled = HashMap<Activity, Int>() // 지금 읽기 모드를 켜 둔 화면과 켤 때 쓴 설정. 메인 스레드에서만 바꾼다

    /**
     * 읽기 모드를 잡는다. NFC가 없거나 꺼져 있으면 null.
     * 태그를 찾은 순간 그 화면에서 가장 나중에 잡은 쪽(holdQuietly 제외)이 결과를 받는다(NFC 처리 스레드에서 불림).
     * 그쪽의 onUri가 null이면(읽기 모드만 유지하는 화면) 태그를 읽지 않는다. 읽는 사이 그쪽이 놓았으면 결과를 버린다.
     */
    fun hold(activity: Activity, ownUri: ((theirUri: String) -> String?)? = null, onUri: ((String) -> Unit)?): Hold? =
        add(activity, onUri, quiet = false, ownUri = ownUri)

    /** 앱이 앞에 있는 동안 읽기 모드만 잡아 둔다. 결과를 받는 쪽을 고를 때 빠진다. */
    fun holdQuietly(activity: Activity): Hold? = add(activity, null, quiet = true)

    fun release(hold: Hold) {
        synchronized(holds) { if (!holds.remove(hold)) return }
        apply(hold.activity)
    }

    /** 잡은 쪽이 있어도 읽기 모드를 끈다(내 명함 화면). 놓으면 다시 켠다. */
    fun pause(activity: Activity): Pause {
        val pause = Pause(activity)
        synchronized(holds) { pauses += pause }
        apply(activity)
        return pause
    }

    fun resume(pause: Pause) {
        synchronized(holds) { if (!pauses.remove(pause)) return }
        apply(pause.activity)
    }

    private fun add(
        activity: Activity,
        onUri: ((String) -> Unit)?,
        quiet: Boolean,
        ownUri: ((theirUri: String) -> String?)? = null,
    ): Hold? {
        val adapter = NfcAdapter.getDefaultAdapter(activity) ?: return null
        if (!adapter.isEnabled) return null
        val hold = Hold(activity, onUri, quiet, ownUri)
        synchronized(holds) { holds += hold }
        // 결과를 받는 화면이 잡으면 읽기 모드를 새로 켠다. 폰을 이미 맞댄 채 들어오면 조용히 잡은 읽기 모드가 상대를
        // 이미 찾아 무시했고, 안드로이드는 같은 태그를 다시 알려 주지 않아서다. 새로 켜면 처음부터 다시 찾는다
        apply(activity, force = !quiet, restart = !quiet)
        return hold
    }

    /**
     * 화면이 앞에 나온 뒤(창이 초점을 받은 뒤) 부른다. 켜야 할 읽기 모드를 한 번 더 켠다.
     * 다른 화면에서 돌아오는 순간에 켜면 안드로이드가 "아직 앞에 있지 않다"며 거절할 때가 있다(갤럭시 S26+에서 확인).
     * 거절돼도 앱에는 알려 주지 않아서, 켠 것으로 알고 꺼진 채 남는다.
     */
    fun reapply(activity: Activity) = apply(activity, force = true)

    /** 잡은 쪽과 끄라는 쪽을 보고 읽기 모드를 켜거나 끈다. */
    private fun apply(activity: Activity, force: Boolean = false, restart: Boolean = false) {
        val (want, quietOnly) = synchronized(holds) {
            val mine = holds.filter { it.activity === activity }
            (mine.isNotEmpty() && pauses.none { it.activity === activity }) to mine.all { it.quiet }
        }
        // 결과를 받는 화면이 없으면(조용히 잡아 둔 것뿐이면) 태그를 찾아도 소리를 내지 않는다.
        // 소리가 나면 사용자는 무언가 됐다고 여기지만, 그 화면에서는 읽힌 태그를 무시하기 때문이다
        var flags = NfcAdapter.FLAG_READER_NFC_A or NfcAdapter.FLAG_READER_NFC_B or NfcAdapter.FLAG_READER_SKIP_NDEF_CHECK
        if (quietOnly) flags = flags or NfcAdapter.FLAG_READER_NO_PLATFORM_SOUNDS
        val current = enabled[activity]
        if (want == (current != null) && current == (if (want) flags else null) && !(force && want)) return
        val adapter = NfcAdapter.getDefaultAdapter(activity) ?: return
        if (want) {
            // restart면(결과를 받는 화면이 잡을 때) 이미 켜져 있어도 끈 뒤 다시 켠다. 같은 설정으로 다시 켜기만 하면 안드로이드가 이미 찾은 상대(맞댄 채 무시한
            // 상대 폰)를 붙잡은 채 새로 찾지 않는다(샤오미 기록: "Not updating discovery parameters, tag connected")
            if (restart && current != null) adapter.disableReaderMode(activity)
            adapter.enableReaderMode(activity, { tag -> deliver(activity, tag) }, flags, null)
            enabled[activity] = flags
        } else {
            adapter.disableReaderMode(activity)
            enabled.remove(activity)
        }
    }

    private fun deliver(activity: Activity, tag: Tag) {
        val target = synchronized(holds) { holds.lastOrNull { it.activity === activity && !it.quiet } } ?: return
        val onUri = target.onUri ?: return
        // 내 주소는 상대 주소를 읽은 뒤, 보내기 직전에 정한다. 읽는 사이 받기 화면을 떠났으면 보내지 않는다
        val ownUri = target.ownUri?.let { own -> { theirs: String -> if (synchronized(holds) { target in holds }) own(theirs) else null } }
        val uri = readUri(tag, ownUri) ?: return
        if (synchronized(holds) { target in holds }) onUri(uri)
    }
}

/**
 * 개발 빌드의 NFC 교환 실험 화면(app/src/debug)이 접촉과 읽기 결과를 지켜보는 곳. 정식 빌드에서는 아무도 등록하지 않아
 * 늘 null이고, 기존 흐름의 동작은 바뀌지 않는다. NFC 처리 스레드에서 불린다.
 */
object NfcProbe {
    interface Listener {
        /** 상대 폰이 이 폰을 카드로 읽기 시작함(카드 흉내의 첫 명령). */
        fun cardTouched()

        /** 이 폰이 상대를 찾아 읽기 시작함. 같은 스레드에서 곧 readFinished가 불린다. */
        fun readStarted()

        /** 이 폰이 상대를 읽어 봄. uri: 읽은 상대 주소(못 읽었으면 null), sent: 내 주소를 보내 상대가 정상 응답함 */
        fun readFinished(uri: String?, sent: Boolean)
    }

    @Volatile
    var listener: Listener? = null
}

/** 실험용: 이미 찾은 태그에서 웹 명함 주소를 한 번 읽는다(읽은 뒤 ownUri로 내 주소를 보냄). 시간이 걸리므로 메인 스레드에서 부르지 않는다. */
fun readNfcUriOnce(tag: Tag, ownUri: ((String) -> String?)?): String? = readUri(tag, ownUri)

private const val NFC_LOG = "NamecardNfc"

/** 개발 빌드에서만 NFC 기록을 남긴다(실험 화면의 기록 포함). */
fun nfcDebugLog(line: String) {
    if (BuildConfig.DEBUG) Log.d(NFC_LOG, line)
}

private fun readUri(tag: Tag, ownUri: ((String) -> String?)?): String? {
    val iso = IsoDep.get(tag) ?: return null
    val started = SystemClock.elapsedRealtime()
    NfcProbe.listener?.readStarted()
    var uri: String? = null
    var sent = false
    return try {
        iso.connect()
        iso.timeout = 2000
        uri = try {
            Type4TagReader.readNdef(ownUri = ownUri, onSent = { sent = it }) { iso.transceive(it) }?.let(NdefUri::firstUri)
        } catch (e: Exception) {
            // 전용 번호 명령에 답하지 않는 태그가 있을 수 있어, 연결을 다시 맺고 표준 번호로만 한 번 더 읽는다
            sent = false
            iso.close()
            iso.connect()
            Type4TagReader.readNdef(listOf(NDEF_AID)) { iso.transceive(it) }?.let(NdefUri::firstUri)
        }
        uri
    } catch (e: Exception) {
        null
    } finally {
        // 시험용 빌드에서만: 태그를 찾은 뒤 주소를 다 읽기까지 걸린 시간
        if (BuildConfig.DEBUG) Log.d(NFC_LOG, "읽기 ${SystemClock.elapsedRealtime() - started}ms, 주소 ${if (uri != null) "읽음" else "못 읽음"}, 내 주소 ${if (sent) "보냄" else "안 보냄"}")
        NfcProbe.listener?.readFinished(uri, sent)
        try {
            iso.close()
        } catch (e: Exception) {
            // 이미 끊김
        }
    }
}
