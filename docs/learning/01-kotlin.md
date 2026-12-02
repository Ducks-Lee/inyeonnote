# Kotlin 기초

## 이 프로젝트에서 어디에 쓰나

안드로이드 앱 전체를 Kotlin으로 쓴다. 화면, 서버 호출, NFC, 캘린더 코드가 모두 Kotlin이다.

## 핵심 개념

1. **`val`과 `var`**: `val`은 다시 넣을 수 없는 값, `var`는 바꿀 수 있는 값. 기본은 `val`로 쓴다.
2. **null 안전**: `String`에는 null을 넣을 수 없고, `String?`에만 넣을 수 있다. null일 수 있는 값은 `?.`와 `?:`로 다룬다. 명함의 부서·홈페이지처럼 없을 수 있는 항목에 쓴다.
3. **data class**: 값만 담는 클래스를 한 줄로 만든다. 비교, 복사(`copy`), 출력이 자동으로 된다.
4. **람다**: `{ x -> x * 2 }`처럼 함수를 값으로 넘긴다. Compose 화면의 버튼 동작이 모두 람다다.
5. **코루틴과 `suspend`**: 서버 호출처럼 오래 걸리는 일을 기다리는 동안 멈춰 섰다가 이어서 실행할 수 있는 함수다.
   - `suspend` 함수는 코루틴 안에서만 부를 수 있다.
   - `suspend`를 붙인다고 저절로 백그라운드에서 도는 것은 아니다.
   - 화면을 멈추지 않으려면 네트워크 라이브러리처럼 스스로 다른 스레드에서 기다리는 함수를 쓰거나, `withContext(Dispatchers.IO)` 안에서 실행한다.

## 코드 예시

```kotlin
data class BusinessCard(
    val name: String,
    val company: String,
    val department: String?,      // 없을 수 있다
    val phones: List<String>,
    val memo: String = "",
)

fun displayTitle(card: BusinessCard): String {
    val dept = card.department ?: "부서 없음"
    return "${card.name} · ${card.company} · $dept"
}

suspend fun loadCard(id: Long): BusinessCard = withContext(Dispatchers.IO) {
    // 서버 호출처럼 오래 걸리는 일을 화면용 스레드가 아닌 곳에서 실행한다
    TODO("서버 호출")
}

fun main() {
    val card = BusinessCard("홍길동", "가나다상사", null, listOf("010-0000-0000"))
    val edited = card.copy(memo = "11월 박람회에서 만남")
    println(displayTitle(edited))
}
```

## 더 볼 공식 문서

- [Kotlin 기초 문법](https://kotlinlang.org/docs/basic-syntax.html)
- [null 안전](https://kotlinlang.org/docs/null-safety.html)
- [코루틴 안내](https://kotlinlang.org/docs/coroutines-guide.html)
- [안드로이드의 Kotlin 코루틴](https://developer.android.com/kotlin/coroutines)
