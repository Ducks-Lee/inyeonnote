# Jetpack Compose 화면

## 이 프로젝트에서 어디에 쓰나

앱의 모든 화면(명함 목록, 확인·수정 화면, 회의 기록, 교환 화면)을 Compose로 만든다.

## 핵심 개념

1. **화면은 함수다**: `@Composable`이 붙은 함수가 화면 조각을 그린다. 함수 안에서 다른 화면 조각을 부르며 조립한다.
2. **상태가 바뀌면 다시 그린다**: 화면을 직접 고치지 않는다. 상태 값을 바꾸면 Compose가 그 값을 쓰는 부분만 다시 그린다.
3. **`remember`와 `mutableStateOf`**: 화면이 다시 그려져도 값을 기억하게 한다. 화면을 돌려도 입력값을 지키려면 `rememberSaveable`을 쓴다.
4. **배치**: `Column`(세로), `Row`(가로), `Box`(겹치기)로 배치한다. 크기와 여백은 `Modifier`로 준다.
5. **상태는 아래로, 이벤트는 위로**: 위쪽 함수가 값을 내려 주면 화면 조각은 그리기만 하고, 사용자가 무엇을 바꾸면 람다로 위에 알린다. 이렇게 하면 화면 조각을 따로 미리 보고 시험할 수 있다.
6. **ViewModel**: 화면 상태와 서버 호출을 화면 밖에 둔다. 화면을 돌려도 상태가 사라지지 않는다.

## 코드 예시

명함 확인·수정 화면의 한 부분이다.

```kotlin
@Composable
fun CardEditForm(
    name: String,
    onNameChange: (String) -> Unit,
    onSave: () -> Unit,
) {
    Column(modifier = Modifier.padding(16.dp)) {
        OutlinedTextField(
            value = name,
            onValueChange = onNameChange,
            label = { Text("이름") },
        )
        Button(onClick = onSave) {
            Text("저장")
        }
    }
}

@Composable
fun CardEditScreen() {
    var name by remember { mutableStateOf("") }
    CardEditForm(
        name = name,
        onNameChange = { name = it },
        onSave = { /* 응용 계층에 저장 요청 */ },
    )
}
```

## 더 볼 공식 문서

- [Compose 기초 과정](https://developer.android.com/courses/jetpack-compose/course)
- [Compose에서 상태 다루기](https://developer.android.com/develop/ui/compose/state)
- [Compose 배치 기초](https://developer.android.com/develop/ui/compose/layouts/basics)
- [ViewModel 개요](https://developer.android.com/topic/libraries/architecture/viewmodel)
