package dev.namecard.app.notices.domain

/**
 * 카카오톡에서 글을 받는 화면 가운데 공지를 보낼 화면 하나를 고른다.
 *
 * 카카오톡에는 대화방으로 보내는 화면과 "나에게" 보내는 화면이 함께 있어서,
 * 그냥 보내면 안드로이드가 고르는 창을 먼저 띄운다. "나에게" 화면을 빼고 하나만 남을 때만
 * 그 화면을 고르고, 그렇지 않으면 null을 돌려 지금처럼 고르는 창이 뜨게 한다.
 * 카카오톡이 화면 구성을 바꿔도 공지가 막히지 않게 하기 위해서다.
 *
 * @param activityNames 카카오톡이 글 공유를 받는 화면의 클래스 이름 목록
 */
fun pickKakaoChatTarget(activityNames: List<String>): String? {
    val chatTargets = activityNames.distinct().filterNot { name ->
        val simple = name.substringAfterLast('.')
        SELF_CHAT_MARKERS.any { simple.contains(it, ignoreCase = true) }
    }
    return chatTargets.singleOrNull()
}

/** "나에게 보내기" 화면의 이름에 들어가는 말. 카카오톡 26.10.1에서는 MemoChatConnectActivity다. */
private val SELF_CHAT_MARKERS = listOf("MemoChat", "SelfChat", "MyChat")
