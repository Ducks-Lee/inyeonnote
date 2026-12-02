# NFC 카드 역할과 읽기 역할

## 이 프로젝트에서 어디에 쓰나

폰 뒷면을 맞대 명함을 교환할 때 쓴다. NFC로는 짧은 식별값만 주고받고, 실제 명함은 서버에서 받는다.

시험 폰(POCO X6 Pro 5G, 안드로이드 15)은 NFC와 카드 역할(HCE)을 지원한다. 폰의 기능 목록을 PC에서 직접 읽어 확인했다.

## 핵심 개념

1. **두 역할**: 한 폰은 교통카드처럼 응답하는 **카드 역할**, 다른 폰은 단말기처럼 읽는 **읽기 역할**을 맡는다. 안드로이드는 역할을 자동으로 나눠 주지 않는다.
2. **카드 역할(HCE)**: `HostApduService`를 상속한 서비스를 만들고 Manifest에 등록한다.
   - 읽는 폰이 보낸 명령을 받아 응답을 돌려준다.
   - 화면이 잠겨 있거나 앱이 꺼져 있을 때도 응답하는지는 기기 설정(보안 NFC 등)에 따라 다르다.
   - 확인 필요.
3. **읽기 역할(reader mode)**: `NfcAdapter.enableReaderMode()`를 켜면 가까운 카드를 찾는다. 찾으면 `IsoDep`으로 명령을 보내고 응답을 받는다.
4. **읽기 역할을 켜면 카드 역할이 꺼진다**: 그래서 "받기"를 누른 폰만 읽기 역할을 켜고, 다른 폰은 카드 역할로 남는다.
5. **AID와 선택 명령**: AID는 카드 역할 서비스를 구분하는 이름표다. 읽는 쪽이 처음에 "이 AID의 서비스를 선택"하는 명령(`00 A4 04 00 길이 AID`)을 보내야 시스템이 우리 서비스로 연결해 준다.
6. **응답 끝의 `90 00`**: "성공"이라는 뜻이다. 읽는 쪽은 응답 끝이 `90 00`인지 확인한 뒤 앞부분을 쓴다.
7. **한 번의 접촉으로 양쪽 교환**: 읽는 쪽은 명령 뒤에 자기 식별값을 붙이고, 카드 쪽은 응답에 자기 식별값을 싣는다. 이 방식이 실제로 되는지는 0단계 실험에서 확인한다.

## 코드 예시

아래 AID `F0 01 02 03 04 05`는 시험용 임시 값이다. `F0`으로 시작하는 AID는 직접 정해 쓰는 용도로 남겨진 범위다.

카드 역할:

```kotlin
// 시험용 임시 AID
val AID = byteArrayOf(0xF0.toByte(), 0x01, 0x02, 0x03, 0x04, 0x05)
val SELECT_HEADER = byteArrayOf(0x00, 0xA4.toByte(), 0x04, 0x00)
val OK = byteArrayOf(0x90.toByte(), 0x00)
val UNKNOWN = byteArrayOf(0x6A.toByte(), 0x82.toByte())   // "찾을 수 없음"

class CardExchangeService : HostApduService() {
    override fun processCommandApdu(commandApdu: ByteArray, extras: Bundle?): ByteArray {
        // 우리 AID를 선택하는 명령인지 먼저 확인한다
        val head = SELECT_HEADER + byteArrayOf(AID.size.toByte()) + AID
        if (commandApdu.size < head.size ||
            !commandApdu.copyOfRange(0, head.size).contentEquals(head)) {
            return UNKNOWN
        }
        val peerToken = commandApdu.copyOfRange(head.size, commandApdu.size)
        // peerToken을 저장해 두고, 내 식별값을 응답한다
        val myToken = "내-교환-식별값".toByteArray()
        return myToken + OK
    }

    override fun onDeactivated(reason: Int) { }
}
```

읽기 역할("받기"를 누른 폰):

```kotlin
nfcAdapter.enableReaderMode(
    activity,
    { tag ->
        val isoDep = IsoDep.get(tag) ?: return@enableReaderMode
        isoDep.use {
            it.connect()
            val myToken = "내-교환-식별값".toByteArray()
            val command = SELECT_HEADER + byteArrayOf(AID.size.toByte()) + AID + myToken
            val response = it.transceive(command)
            val ok = response.size >= 2 &&
                response.copyOfRange(response.size - 2, response.size).contentEquals(OK)
            if (ok) {
                val peerToken = response.copyOfRange(0, response.size - 2)
                // peerToken으로 서버에 교환 요청
            }
        }
    },
    NfcAdapter.FLAG_READER_NFC_A or NfcAdapter.FLAG_READER_SKIP_NDEF_CHECK,
    null,
)
```

선택 명령 뒤에 식별값을 붙여 보내는 형식은 표준 선택 명령에서 벗어난다. 시스템이 이 명령을 그대로 우리 서비스에 넘기는지는 0단계 실험에서 확인한다. 안 되면 선택 명령과 식별값 교환을 두 번의 명령으로 나눈다.

카드 역할 서비스 등록(`AndroidManifest.xml`):

```xml
<uses-permission android:name="android.permission.NFC" />
<uses-feature android:name="android.hardware.nfc.hce" android:required="false" />

<service
    android:name=".CardExchangeService"
    android:exported="true"
    android:permission="android.permission.BIND_NFC_SERVICE">
    <intent-filter>
        <action android:name="android.nfc.cardemulation.action.HOST_APDU_SERVICE" />
    </intent-filter>
    <meta-data
        android:name="android.nfc.cardemulation.host_apdu_service"
        android:resource="@xml/apduservice" />
</service>
```

AID 목록(`res/xml/apduservice.xml`):

```xml
<host-apdu-service xmlns:android="http://schemas.android.com/apk/res/android"
    android:description="@string/nfc_service_description"
    android:requireDeviceUnlock="false">
    <aid-group android:description="@string/nfc_aid_description"
        android:category="other">
        <aid-filter android:name="F00102030405" />
    </aid-group>
</host-apdu-service>
```

NFC는 실행 중에 사용자에게 허락받는 권한이 아니다. Manifest 선언만 있으면 된다.

## 더 볼 공식 문서

- [카드 역할 기능(HCE) 개요](https://developer.android.com/develop/connectivity/nfc/hce)
- [NFC 기초](https://developer.android.com/develop/connectivity/nfc/nfc)
- [기술 결정 기록: 폰끼리 교환](../decisions/005-contact-exchange.md)
