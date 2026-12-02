package dev.namecard.app.exchange.domain

// 도메인 계층: 명함을 찍어 읽은 결과를 [내 명함] 입력 칸에 채우는 규칙. [명함 추가] 화면과 같은 규칙을 쓴다.

/**
 * 읽은 결과(scanned)를 지금 입력 칸(form)에 채운다. 저장은 하지 않는다. 사용자가 확인하고 [저장]을 누른다.
 * - 결과에 값이 있는 칸은 결과로 바꾼다. 사용자가 이미 적은 칸이라도 바꾼다(촬영 버튼을 누른 뜻).
 * - 결과가 빈 칸은 사용자가 적은 값을 그대로 둔다.
 * - 전화번호는 결과에 하나라도 있으면 목록 전체를 바꾼다.
 * - 명함에 인쇄되지 않는 칸(주요 경력, 관심사)은 결과에 있어도 쓰지 않고 그대로 둔다.
 */
fun fillMyCardFromScan(form: CardContent, scanned: CardContent): CardContent {
    fun pick(current: String, found: String) = found.trim().ifEmpty { current }
    val phones = scanned.phones.map { it.trim() }.filter { it.isNotEmpty() }
    return form.copy(
        name = pick(form.name, scanned.name),
        company = pick(form.company, scanned.company),
        department = pick(form.department, scanned.department),
        title = pick(form.title, scanned.title),
        phones = phones.ifEmpty { form.phones },
        email = pick(form.email, scanned.email),
        address = pick(form.address, scanned.address),
        website = pick(form.website, scanned.website),
    )
}
