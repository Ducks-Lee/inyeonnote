# 계층 분리

## 이 프로젝트에서 어디에 쓰나

서버와 앱 모두 코드를 역할별로 나눈다. 무료 한도 같은 규칙을 데이터베이스나 화면 없이 테스트하고, AI 서비스나 데이터베이스를 바꿔도 규칙 코드는 그대로 두기 위해서다.

## 핵심 개념

1. **네 계층**:
   - 표현: 요청이나 화면 입력을 받아 형식만 검증한다.
   - 응용: 한 작업의 순서를 조립한다. 예: "한도 차감 → 명함 읽기 → 검증 → 결과 반환".
   - 도메인: 계산과 판단. 다른 계층을 모른다.
   - 인프라: 데이터베이스, 외부 API, 기기 기능.
2. **의존 방향**: 표현 → 응용 → 도메인. 인프라는 도메인이 정한 인터페이스를 구현한다. 도메인은 아무것도 불러오지 않는다.
3. **인터페이스로 끊기**: 응용 계층은 "명함 읽기 기능"이라는 약속만 안다. 실제로 Claude API를 부르는 코드는 인프라에 있고, 테스트에서는 가짜로 바꿔 끼운다.
4. **규모에 맞게**: 빈 껍데기 파일이나 쓰지 않는 추상화는 만들지 않는다.

## 코드 예시

아래는 파일 네 개를 한곳에 모아 보인 것이다. 실제로는 파일마다 필요한 `import`를 붙인다.

```python
# domain/quota.py — 규칙. 다른 계층을 불러오지 않는다
def can_use(used_today: int, daily_limit: int) -> bool:
    return used_today < daily_limit

# domain/ports.py — 도메인이 정한 약속
from typing import Protocol

class CardReader(Protocol):
    def read(self, image: bytes) -> dict: ...

# application/register_card.py — 순서 조립
from domain.quota import can_use
from domain.ports import CardReader

class QuotaExceeded(Exception): ...

def register_card(image: bytes, reader: CardReader,
                  used_today: int, daily_limit: int) -> dict:
    if not can_use(used_today, daily_limit):
        raise QuotaExceeded()
    return reader.read(image)

# infra/claude_reader.py — 약속을 실제로 구현 (Claude API 호출)

# tests/test_quota.py — 도메인 규칙은 단독으로 시험한다
def test_can_use():
    assert can_use(19, 20) is True
    assert can_use(20, 20) is False

# tests/test_register_card.py — 가짜 읽기 기능을 끼워 순서를 시험한다
import pytest

class FakeReader:
    def read(self, image: bytes) -> dict:
        return {"name": "홍길동"}

def test_register_card_reads_when_quota_left():
    assert register_card(b"", FakeReader(), 0, 20)["name"] == "홍길동"

def test_register_card_stops_when_quota_used_up():
    with pytest.raises(QuotaExceeded):
        register_card(b"", FakeReader(), 20, 20)
```

## 이 프로젝트의 폴더

지금은 기능 모듈 안에서 계층을 나눈다. 명함 모듈(`server/src/namecard_server/cards/`)을 예로 들면 다음과 같다.

| 하려는 일 | 고칠 곳 |
|---|---|
| 규칙 변경(항목 검증 등) | `cards/domain.py` |
| 작업 순서 변경 | `cards/application.py` |
| API 주소 추가 | `cards/api.py` |
| 데이터베이스 | `cards/infra/`, 표 구조는 `cards/migrations/` |

모듈을 나누는 이유와 모듈 사이 규칙은 [디자인 패턴 비교](11-design-patterns.md)에 있다.
앱 쪽까지 포함한 표는 [전체 구조의 "무엇을 고치려면 어디를 보나"](../architecture.md#무엇을-고치려면-어디를-보나)에 있다.

## 더 볼 공식 문서

- [안드로이드 앱 아키텍처 안내](https://developer.android.com/topic/architecture)
- [전체 구조](../architecture.md)
