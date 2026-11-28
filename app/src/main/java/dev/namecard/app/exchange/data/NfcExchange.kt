package dev.namecard.app.exchange.data

import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.nfc.cardemulation.HostApduService
import android.nfc.tech.IsoDep
import android.os.Bundle
import dev.namecard.app.exchange.domain.NdefUri
import dev.namecard.app.exchange.domain.SW_NOT_FOUND
import dev.namecard.app.exchange.domain.Type4TagEmulator
import dev.namecard.app.exchange.domain.Type4TagReader

// 데이터 계층(안드로이드 NFC 연동): 폰을 맞대 웹 명함 주소를 넘기기.
// 보내는 폰: 내 명함 화면이 앞에 보이는 동안에만 NfcShare.uri에 주소를 두고, CardHceService가 태그처럼 답한다.
// 화면이 가려지면(홈 버튼 등) 주소를 지운다. 잠긴 폰은 답하지 않는다(res/xml/apdu_service.xml의 requireDeviceUnlock).
// 받는 폰: "NFC로 받기" 화면이 열려 있는 동안 읽기 모드를 켠다. 읽기 모드에서는 그 폰의 카드 흉내가 꺼진다.

/** 지금 NFC로 내보낼 웹 명함 주소. 내 명함 화면이 보일 때만 값이 있다. */
object NfcShare {
    @Volatile
    var uri: String? = null
}

/** NFC 태그 흉내 서비스. 주소가 없으면(내 명함 화면이 닫혀 있으면) 태그 앱이 없다고 답한다. */
class CardHceService : HostApduService() {
    private var emulator: Type4TagEmulator? = null
    private var servingUri: String? = null

    override fun processCommandApdu(commandApdu: ByteArray?, extras: Bundle?): ByteArray {
        val apdu = commandApdu ?: return SW_NOT_FOUND
        val uri = NfcShare.uri ?: return SW_NOT_FOUND
        if (emulator == null || servingUri != uri) {
            emulator = Type4TagEmulator(NdefUri.message(uri))
            servingUri = uri
        }
        return emulator!!.process(apdu)
    }

    override fun onDeactivated(reason: Int) {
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

/** 읽기 모드를 켠다. 태그에서 주소를 읽으면 onUri를 부른다(NFC 처리 스레드에서 불림). 끌 때는 stopNfcReading. */
fun startNfcReading(activity: Activity, onUri: (String) -> Unit): Boolean {
    val adapter = NfcAdapter.getDefaultAdapter(activity) ?: return false
    if (!adapter.isEnabled) return false
    val flags = NfcAdapter.FLAG_READER_NFC_A or NfcAdapter.FLAG_READER_NFC_B or NfcAdapter.FLAG_READER_SKIP_NDEF_CHECK
    adapter.enableReaderMode(activity, { tag -> readUri(tag)?.let(onUri) }, flags, null)
    return true
}

fun stopNfcReading(activity: Activity) {
    NfcAdapter.getDefaultAdapter(activity)?.disableReaderMode(activity)
}

private fun readUri(tag: Tag): String? {
    val iso = IsoDep.get(tag) ?: return null
    return try {
        iso.connect()
        iso.timeout = 2000
        Type4TagReader.readNdef { iso.transceive(it) }?.let(NdefUri::firstUri)
    } catch (e: Exception) {
        null
    } finally {
        try {
            iso.close()
        } catch (e: Exception) {
            // 이미 끊김
        }
    }
}
