package dev.namecard.app.exchange.domain

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ExchangeRulesTest {
    private val base = "https://api.example.com"
    private val token = "AbCdEfGhIjKlMnOpQrStUvWxYz012345_-xy"

    // --- 웹 명함 주소 ---

    @Test
    fun link_is_built_and_read_back() {
        val link = WebCardLink.build("$base/", token)
        assertEquals("$base/c/$token", link)
        assertEquals(token, WebCardLink.tokenOf(link, base))
        assertEquals(token, WebCardLink.tokenOf("  $link\n", base))
        assertEquals(token, WebCardLink.tokenOf("HTTPS://API.EXAMPLE.COM/c/$token", base))
        assertEquals(token, WebCardLink.tokenOf("https://api.example.com:443/c/$token", base))
    }

    @Test
    fun only_this_server_link_is_accepted() {
        assertNull(WebCardLink.tokenOf("https://evil.example.com/c/$token", base))
        // 연락처 파일 주소는 앱 링크로 받아도 미리보기로 열지 않는다(브라우저로 넘김)
        assertNull(WebCardLink.tokenOf("https://api.example.com/c/$token.vcf", base))
        assertNull(WebCardLink.tokenOf("http://api.example.com/c/$token", base)) // 방식이 다름
        assertNull(WebCardLink.tokenOf("https://api.example.com:8443/c/$token", base))
        assertNull(WebCardLink.tokenOf("https://api.example.com.evil.com/c/$token", base))
        assertNull(WebCardLink.tokenOf("https://user@api.example.com/c/$token", base))
        assertNull(WebCardLink.tokenOf("https://api.example.com/c/$token?x=1", base))
        assertNull(WebCardLink.tokenOf("https://api.example.com/c/$token/more", base))
        assertNull(WebCardLink.tokenOf("https://api.example.com/x/$token", base))
        assertNull(WebCardLink.tokenOf("https://api.example.com/c/short", base))
        assertNull(WebCardLink.tokenOf("아무 글", base))
        assertNull(WebCardLink.tokenOf("$base/c/$token", "")) // 서버 주소가 없는 빌드
    }

    @Test
    fun base_with_path_and_port() {
        val local = "http://localhost:8000/api"
        assertEquals(token, WebCardLink.tokenOf("http://localhost:8000/api/c/$token", local))
        assertNull(WebCardLink.tokenOf("http://localhost:8000/c/$token", local))
    }

    // --- 공개 칸 ---

    private val full = CardContent(
        name = "김교환", company = "가나다상사", department = "영업부", title = "과장",
        phones = listOf("010-0234-5678"), email = "a@example.com", career = "경력", interests = "등산",
    )

    @Test
    fun only_public_blanks_other_fields() {
        val shown = full.onlyPublic(CardField.defaultPublic)
        assertEquals(CardContent(name = "김교환", company = "가나다상사", title = "과장"), shown)
        assertEquals(listOf("이름" to "김교환", "회사" to "가나다상사", "직함" to "과장"), shown.shownRows())
    }

    @Test
    fun check_my_card() {
        assertNull(checkMyCard(full, CardField.defaultPublic))
        assertEquals("이름과 회사 중 하나는 넣어 주세요", checkMyCard(CardContent(title = "과장"), CardField.defaultPublic))
        assertEquals(
            "이름이나 회사 중 하나는 공개해야 상대 명함 목록에 저장됩니다",
            checkMyCard(full, setOf(CardField.TITLE)),
        )
        assertEquals(
            "주요 경력은 ${MAX_CAREER}자까지 쓸 수 있습니다",
            checkMyCard(full.copy(career = "가".repeat(MAX_CAREER + 1)), CardField.defaultPublic),
        )
    }

    // --- NFC ---

    @Test
    fun ndef_uri_record_round_trip() {
        val link = "$base/c/$token"
        val msg = NdefUri.message(link)
        assertEquals(0xD1.toByte(), msg[0])
        assertEquals(0x04.toByte(), msg[4]) // https:// 줄임 번호
        assertEquals(link, NdefUri.firstUri(msg))
        assertEquals("http://localhost:8000/c/$token", NdefUri.firstUri(NdefUri.message("http://localhost:8000/c/$token")))
    }

    @Test
    fun broken_ndef_is_ignored() {
        assertNull(NdefUri.firstUri(byteArrayOf()))
        assertNull(NdefUri.firstUri(byteArrayOf(0xD1.toByte(), 0x01, 0x30, 'U'.code.toByte(), 0x04)))
        // 주소가 아닌 기록(글 기록 'T')만 있으면 null
        assertNull(NdefUri.firstUri(byteArrayOf(0xD1.toByte(), 0x01, 0x03, 'T'.code.toByte(), 0x02, 'k'.code.toByte(), 'o'.code.toByte())))
    }

    @Test
    fun reader_reads_link_from_emulated_tag() {
        val link = "$base/c/$token" + "" // 짧은 주소
        val emulator = Type4TagEmulator(NdefUri.message(link))
        val ndef = Type4TagReader.readNdef(transceive = emulator::process)
        assertEquals(link, ndef?.let(NdefUri::firstUri))
    }

    @Test
    fun reader_reads_in_chunks_for_long_link() {
        val link = "$base/c/" + "a".repeat(64) + "/" + "b".repeat(100)
        val emulator = Type4TagEmulator(NdefUri.message(link))
        assertEquals(link, Type4TagReader.readNdef(transceive = emulator::process)?.let(NdefUri::firstUri))
    }

    @Test
    fun emulator_requires_app_selection_and_known_files() {
        val emulator = Type4TagEmulator(NdefUri.message("$base/c/$token"))
        assertArrayEquals(SW_NOT_FOUND, emulator.process(hex("00A4000C02E104"))) // 앱을 먼저 골라야 한다
        assertArrayEquals(SW_NOT_FOUND, emulator.process(hex("00A4040007A0000000031010"))) // 다른 앱
        assertArrayEquals(SW_NOT_FOUND, emulator.process(hex("00B0000002"))) // 고른 파일 없음
        assertArrayEquals(SW_OK, emulator.process(hex("00A4040007D276000085010100")))
        assertArrayEquals(SW_NOT_FOUND, emulator.process(hex("00A4000C02E105")))
        assertArrayEquals(SW_OK, emulator.process(hex("00A4000C02E103")))
        val cc = emulator.process(hex("00B000000F"))
        assertEquals(17, cc.size)
        assertArrayEquals(hex("000F20"), cc.copyOfRange(0, 3))
        assertArrayEquals(hex("E104"), cc.copyOfRange(9, 11))
        assertArrayEquals(SW_UNSUPPORTED, emulator.process(hex("00D6000001FF"))) // 쓰기 명령은 지원하지 않음
        assertArrayEquals(SW_UNSUPPORTED, emulator.process(byteArrayOf(0x00)))
    }

    @Test
    fun reader_selects_app_aid_first() {
        val link = "$base/c/$token"
        val emulator = Type4TagEmulator(NdefUri.message(link))
        val selects = mutableListOf<String>()
        val ndef = Type4TagReader.readNdef { apdu ->
            if (apdu[1] == 0xA4.toByte() && apdu[2] == 0x04.toByte()) selects += apdu.joinToString("") { "%02X".format(it) }
            emulator.process(apdu)
        }
        assertEquals(link, ndef?.let(NdefUri::firstUri))
        assertEquals(listOf("00A4040009F04E414D454341524400"), selects) // 전용 번호로 바로 고른다
    }

    @Test
    fun reader_falls_back_to_ndef_aid_when_app_aid_is_missing() {
        // 표준 NDEF 번호만 아는 태그(실제 NFC 태그나 옛 판 앱)
        val link = "$base/c/$token"
        val emulator = Type4TagEmulator(NdefUri.message(link))
        val ndef = Type4TagReader.readNdef { apdu ->
            if (apdu[1] == 0xA4.toByte() && apdu[2] == 0x04.toByte() && apdu[4] == 0x09.toByte()) SW_NOT_FOUND else emulator.process(apdu)
        }
        assertEquals(link, ndef?.let(NdefUri::firstUri))
    }

    @Test
    fun reader_can_read_with_ndef_aid_only() {
        // 전용 번호 명령이 응답 없이 끝났을 때 다시 읽는 경로: 표준 번호로만 고른다
        val link = "$base/c/$token"
        val emulator = Type4TagEmulator(NdefUri.message(link))
        val selects = mutableListOf<Int>()
        val ndef = Type4TagReader.readNdef(listOf(NDEF_AID)) { apdu ->
            if (apdu[1] == 0xA4.toByte() && apdu[2] == 0x04.toByte()) selects += apdu[4].toInt()
            emulator.process(apdu)
        }
        assertEquals(link, ndef?.let(NdefUri::firstUri))
        assertEquals(listOf(7), selects)
    }

    @Test
    fun emulator_answers_app_aid() {
        val emulator = Type4TagEmulator(NdefUri.message("$base/c/$token"))
        assertArrayEquals(SW_OK, emulator.process(hex("00A4040009F04E414D454341524400")))
        assertArrayEquals(SW_OK, emulator.process(hex("00A4000C02E104")))
    }

    // --- 한 번 맞대 서로 주고받기 ---

    @Test
    fun one_touch_reads_their_link_and_sends_mine() {
        val theirs = "$base/c/$token"
        val mine = "$base/c/" + "Z".repeat(40)
        val received = mutableListOf<String>()
        val emulator = Type4TagEmulator(NdefUri.message(theirs)) { received += it }
        val seen = mutableListOf<String>()
        val ndef = Type4TagReader.readNdef(ownUri = { seen += it; mine }, transceive = emulator::process)
        assertEquals(theirs, ndef?.let(NdefUri::firstUri))
        assertEquals(listOf(theirs), seen) // 내 주소를 정하기 전에 읽은 상대 주소를 넘겨 준다
        assertEquals(listOf(mine), received)
    }

    @Test
    fun reader_reports_whether_peer_took_my_link() {
        val link = "$base/c/$token"
        val mine = "$base/c/mine"
        val results = mutableListOf<Boolean>()
        // 받음
        Type4TagReader.readNdef(ownUri = { mine }, onSent = { results += it }, transceive = Type4TagEmulator(NdefUri.message(link)) { }::process)
        // 옛 판 앱: 전용 명령을 모름
        Type4TagReader.readNdef(ownUri = { mine }, onSent = { results += it }, transceive = Type4TagEmulator(NdefUri.message(link))::process)
        // 보내는 도중 끊김
        val emulator = Type4TagEmulator(NdefUri.message(link)) { }
        Type4TagReader.readNdef(ownUri = { mine }, onSent = { results += it }) { apdu ->
            if ((apdu[0].toInt() and 0xFF) == PeerUri.CLA) throw java.io.IOException("끊김") else emulator.process(apdu)
        }
        assertEquals(listOf(true, false, false), results)
        // 보내지 않았으면 알리지 않는다
        Type4TagReader.readNdef(ownUri = { null }, onSent = { results += it }, transceive = emulator::process)
        assertEquals(3, results.size)
    }

    @Test
    fun my_link_is_not_sent_when_caller_refuses_their_link() {
        // 읽은 주소가 이 앱 서버의 명함이 아니거나 받기 화면을 떠났으면 부르는 쪽이 null을 돌려주고, 보내지 않는다
        val received = mutableListOf<String>()
        val emulator = Type4TagEmulator(NdefUri.message("https://evil.example/c/$token")) { received += it }
        val ndef = Type4TagReader.readNdef(ownUri = { null }, transceive = emulator::process)
        assertEquals("https://evil.example/c/$token", ndef?.let(NdefUri::firstUri))
        assertTrue(received.isEmpty())
    }

    @Test
    fun my_link_is_not_sent_when_selected_by_standard_aid() {
        // 표준 번호로만 읽히는 상대(실제 NFC 태그, 옛 판 앱)에게는 보내지 않는다
        val received = mutableListOf<String>()
        val emulator = Type4TagEmulator(NdefUri.message("$base/c/$token")) { received += it }
        val sent = mutableListOf<Int>()
        val ndef = Type4TagReader.readNdef(listOf(NDEF_AID), ownUri = { "$base/c/mine" }) { apdu ->
            sent += apdu[0].toInt() and 0xFF
            emulator.process(apdu)
        }
        assertEquals("$base/c/$token", ndef?.let(NdefUri::firstUri))
        assertTrue(received.isEmpty())
        assertTrue(PeerUri.CLA !in sent)
    }

    @Test
    fun reading_still_works_when_peer_cannot_take_my_link() {
        val link = "$base/c/$token"
        // 옛 판 앱: 전용 명령을 모른다
        val old = Type4TagEmulator(NdefUri.message(link))
        assertEquals(link, Type4TagReader.readNdef(ownUri = { "$base/c/mine" }, transceive = old::process)?.let(NdefUri::firstUri))
        // 보내는 도중 연결이 끊겨도 읽은 주소는 남는다
        val emulator = Type4TagEmulator(NdefUri.message(link)) { }
        val ndef = Type4TagReader.readNdef(ownUri = { "$base/c/mine" }) { apdu ->
            if ((apdu[0].toInt() and 0xFF) == PeerUri.CLA) throw java.io.IOException("끊김") else emulator.process(apdu)
        }
        assertEquals(link, ndef?.let(NdefUri::firstUri))
        // 내 주소가 없으면 보내지 않는다
        val sent = mutableListOf<Int>()
        Type4TagReader.readNdef { apdu ->
            sent += apdu[0].toInt() and 0xFF
            emulator.process(apdu)
        }
        assertTrue(PeerUri.CLA !in sent)
    }

    @Test
    fun emulator_takes_peer_link_only_after_app_aid_and_well_formed() {
        val received = mutableListOf<String>()
        val emulator = Type4TagEmulator(NdefUri.message("$base/c/$token")) { received += it }
        val command = PeerUri.command("$base/c/mine")!!
        assertArrayEquals(SW_NOT_FOUND, emulator.process(command)) // 앱을 먼저 골라야 한다
        assertArrayEquals(SW_OK, emulator.process(hex("00A4040007D276000085010100")))
        assertArrayEquals(SW_NOT_FOUND, emulator.process(command)) // 표준 번호로 고른 상대는 받지 않는다
        assertArrayEquals(SW_OK, emulator.process(hex("00A4040009F04E414D454341524400")))
        assertArrayEquals(SW_WRONG_PARAMS, emulator.process(hex("8010000003C3"))) // 길이가 맞지 않음
        assertArrayEquals(SW_WRONG_PARAMS, emulator.process(hex("8010000002C328"))) // UTF-8이 아님
        assertArrayEquals(SW_OK, emulator.process(command + byteArrayOf(0x00))) // 끝에 받을 길이가 붙어도 된다
        assertEquals(listOf("$base/c/mine"), received)
        // 받는 쪽이 없는 카드 흉내는 전용 명령을 모른다(지금까지와 같음)
        val plain = Type4TagEmulator(NdefUri.message("$base/c/$token"))
        plain.process(hex("00A4040009F04E414D454341524400"))
        assertArrayEquals(SW_UNSUPPORTED, plain.process(command))
    }

    @Test
    fun peer_command_refuses_empty_or_too_long_link() {
        assertNull(PeerUri.command(""))
        assertNull(PeerUri.command("a".repeat(256)))
        assertEquals(5 + 255, PeerUri.command("a".repeat(255))?.size)
        assertEquals("가나", PeerUri.parse(PeerUri.command("가나")!!))
    }

    @Test
    fun reader_gives_up_when_tag_is_not_ours() {
        assertNull(Type4TagReader.readNdef { SW_NOT_FOUND })
    }
}
