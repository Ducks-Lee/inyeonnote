# FastAPI 서버

## 이 프로젝트에서 어디에 쓰나

서버 전체를 FastAPI로 만든다. 앱의 요청을 받아 로그인을 확인하고, 한도를 계산하고, AI 모델을 부르고, 데이터베이스에 저장한다. 웹 명함 페이지도 서버가 보여 준다.

## 핵심 개념

1. **경로 함수**: `@app.post("/cards")`처럼 주소와 함수를 묶는다. 함수가 돌려준 값이 JSON 응답이 된다.
2. **Pydantic 모델**: 요청과 응답의 모양을 클래스로 정한다. 형식이 틀린 요청은 함수가 실행되기 전에 거절된다.
3. **의존성 주입(`Depends`)**: "로그인한 사용자 가져오기", "데이터베이스 연결 가져오기" 같은 공통 준비를 함수로 만들어 경로마다 끼운다. 테스트할 때 가짜로 바꿔 끼우기 쉽다.
4. **`async`**: 외부 호출을 기다리는 동안 다른 요청을 처리한다.
   - 단, `async def` 안에서는 비동기 라이브러리만 기다려야 한다.
   - 기다리는 방식의 라이브러리(구글 신원 확인, Claude SDK의 기본 클라이언트)를 그대로 부르면 그동안 서버 전체가 멈춘다.
   - 그런 호출은 일반 `def` 경로 함수에 두면 FastAPI가 따로 돌려 준다.
5. **자동 문서**: 서버를 켜면 `/docs`에서 모든 API를 보고 직접 시험할 수 있다.

## 코드 예시

```python
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI()

class CardIn(BaseModel):
    name: str
    company: str
    phones: list[str] = []
    memo: str = ""

class CardOut(CardIn):
    id: int

async def current_user_id() -> int:
    # 자리만 잡아 둔 예시라 지금은 항상 401(로그인 필요)을 돌려준다.
    # 실제로는 요청 헤더의 로그인 정보를 확인해 사용자 번호를 돌려준다.
    raise HTTPException(status_code=401)

@app.post("/cards", response_model=CardOut)
async def create_card(card: CardIn, user_id: int = Depends(current_user_id)):
    # 표현 계층: 형식 검증만 하고 응용 계층에 넘긴다
    ...
```

실행: `uv run --with "fastapi[standard]" fastapi dev main.py` 후 PC 브라우저에서 `http://127.0.0.1:8000/docs`를 연다.

`127.0.0.1`은 "이 기기 자신"이라는 뜻이라 폰에서 이 주소를 쓰면 PC가 아니라 폰 자신을 찾는다. 폰에서 PC 서버에 붙으려면 서버를 `--host 0.0.0.0`으로 띄우고 PC의 내부 IP 주소를 쓰거나, USB로 연결한 상태에서 `adb reverse tcp:8000 tcp:8000`을 실행한다.

## 더 볼 공식 문서

- [FastAPI 자습서](https://fastapi.tiangolo.com/tutorial/)
- [요청 본문과 Pydantic 모델](https://fastapi.tiangolo.com/tutorial/body/)
- [의존성](https://fastapi.tiangolo.com/tutorial/dependencies/)
- [테스트](https://fastapi.tiangolo.com/tutorial/testing/)
