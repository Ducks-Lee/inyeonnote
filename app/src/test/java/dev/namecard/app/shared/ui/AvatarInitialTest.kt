package dev.namecard.app.shared.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class AvatarInitialTest {
    @Test fun 한글_이름은_첫_글자() = assertEquals("김", avatarInitial("김민수"))

    @Test fun 영문은_대문자() = assertEquals("J", avatarInitial("jane doe"))

    @Test fun 앞뒤_공백은_무시() = assertEquals("이", avatarInitial("  이영희 "))

    @Test fun 이름이_없으면_회사() = assertEquals("네", avatarInitial(" ", "네모상사"))

    @Test fun 둘_다_없으면_물음표() = assertEquals("?", avatarInitial("", ""))

    @Test fun 이모지는_반으로_자르지_않음() = assertEquals("😀", avatarInitial("😀웃음"))

    @Test fun 숫자는_그대로() = assertEquals("3", avatarInitial("3M"))
}
