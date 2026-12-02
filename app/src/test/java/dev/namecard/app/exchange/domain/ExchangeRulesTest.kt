package dev.namecard.app.exchange.domain

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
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

    @Test
    fun reader_gives_up_when_tag_is_not_ours() {
        assertNull(Type4TagReader.readNdef { SW_NOT_FOUND })
    }
}
