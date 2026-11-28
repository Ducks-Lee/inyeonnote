package dev.namecard.app

import android.app.Application
import dev.namecard.app.cards.data.ApiCardRepository
import dev.namecard.app.cards.data.createApiClient
import dev.namecard.app.cards.domain.CardRepository

// 조립: 앱 전체에서 함께 쓰는 객체를 한 곳에서 만든다. 화면은 도메인 인터페이스로만 받는다.
class NamecardApplication : Application() {
    val cardRepository: CardRepository by lazy {
        ApiCardRepository(createApiClient(BuildConfig.API_BASE_URL, BuildConfig.DEV_USER), BuildConfig.API_BASE_URL)
    }
}
