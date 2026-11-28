package dev.namecard.app.exchange.domain

import java.net.URI

// 도메인 계층: 웹 명함 주소 만들기와 읽기.
// 주소 모양: {앱이 쓰는 서버 주소}/c/{주소 값}. QR, 공유 링크, NFC 모두 이 주소 하나를 담는다.
// 읽을 때는 이 앱의 서버 주소와 정확히 같은 곳(방식, 호스트, 포트)을 가리키는 주소만 받는다.
// 다른 사이트 주소를 담은 QR을 읽어 그쪽으로 요청을 보내는 일을 막기 위해서다.

private val TOKEN = Regex("^[A-Za-z0-9_-]{32,64}$")

object WebCardLink {
    fun build(apiBase: String, token: String): String = apiBase.trimEnd('/') + "/c/" + token

    /** 웹 명함 주소에서 주소 값을 꺼낸다. 이 앱 서버의 웹 명함 주소가 아니면 null. */
    fun tokenOf(text: String, apiBase: String): String? {
        if (apiBase.isBlank()) return null
        val link = parse(text.trim()) ?: return null
        val base = parse(apiBase.trimEnd('/')) ?: return null
        if (link.scheme?.lowercase() != base.scheme?.lowercase()) return null
        if (link.host?.lowercase() != base.host?.lowercase() || link.host.isNullOrBlank()) return null
        if (portOf(link) != portOf(base)) return null
        if (link.rawQuery != null || link.rawFragment != null || link.rawUserInfo != null) return null
        val prefix = (base.rawPath ?: "").trimEnd('/') + "/c/"
        val path = link.rawPath ?: return null
        if (!path.startsWith(prefix)) return null
        val token = path.removePrefix(prefix)
        return token.takeIf { TOKEN.matches(it) }
    }

    private fun parse(text: String): URI? = try {
        URI(text)
    } catch (e: Exception) {
        null
    }

    private fun portOf(uri: URI): Int = when {
        uri.port != -1 -> uri.port
        uri.scheme.equals("https", ignoreCase = true) -> 443
        else -> 80
    }
}
