# Claude API로 명함 읽기

## 이 프로젝트에서 어디에 쓰나

서버가 명함 사진을 Claude API에 보내고, 이름·회사·연락처·손글씨 메모를 정해진 형식으로 받는다. 회의 글 요약에도 Claude API를 쓰는 안을 제안한 상태다(확정 전).

실제 코드: 서버 `cards/infra/claude.py`(요청 만들기, 응답 해석, 사진 줄이기). 요금을 줄인 방법과 측정 수치는 [결정 기록 003](../decisions/003-card-recognition.md)에 있다.

## 핵심 개념

1. **API 키는 서버에만**: 앱에 키를 넣으면 누구나 꺼내 쓸 수 있다. 앱은 우리 서버만 부른다. 서버는 `.env`의 `NAMECARD_ANTHROPIC_API_KEY`에서 읽고, 비어 있으면 인식 기능만 끈다(나머지 기능은 그대로 돈다).
2. **사진 입력과 요금**: 사진을 base64 문자열로 바꿔 메시지에 넣는다. 사진 토큰은 넓이에 거의 비례한다(실측: 긴 변 768, 1024, 1280, 1600에서 512, 859, 1,342, 2,096토큰). 긴 변을 1600에서 1024로 줄이자 입력 토큰이 2,096에서 859로 줄었고 결과는 같았다. 명함 테두리 밖 배경도 토큰이라 앱에서 잘라 보낸다.
3. **형식 강제 출력**: `output_config`의 `format`에 JSON 형식(JSON Schema)을 주면 그 형식에 맞는 JSON만 돌아온다. 키 이름도 출력 토큰이므로 한 글자 키(`n`=이름, `p`=전화번호 목록, `h`=손글씨 등)를 쓰고 서버에서 원래 이름으로 바꾼다.
4. **모델이 보는 것은 지시문과 형식뿐**: 파이썬 주석은 모델에 전달되지 않는다. 칸마다 무엇을 넣을지는 지시문(system)에 적는다.
5. **프롬프트 캐시**: 매번 같은 앞부분(지시문)에 `cache_control`을 붙이면, 5분 안의 다음 호출은 그 부분을 10분의 1 값으로 읽는다. 처음 한 번은 1.25배로 쓴다.
    - Haiku 5.5는 512토큰 이상이어야 캐시가 된다.
    - 캐시가 됐는지는 응답의 `usage.cache_creation_input_tokens`(쓰기)와 `usage.cache_read_input_tokens`(읽기)로 확인한다.
    - 매번 바뀌는 사진은 캐시 지점 뒤(사용자 메시지)에 둔다.
6. **생각과 노력 단계**: 모델이 생각하는 데 쓴 토큰도 출력 요금이다. 명함 읽기는 생각이 필요 없어 `thinking: {"type": "disabled"}`, `output_config.effort: "low"`로 둔다. 생각 설정을 바꾸면 캐시가 깨진다.
7. **Haiku 5.5에서 보내면 안 되는 값**: `temperature`, `top_p`, `top_k`, 그리고 답의 앞부분을 미리 채우는 방식(prefill)은 400 오류가 난다.
8. **종료 상태 확인**: 모델이 거절하면 `stop_reason`이 `"refusal"`, 출력 상한에 걸리면 `"max_tokens"`다. 둘 다 결과가 없거나 잘렸으므로 실패로 처리한다. 요금은 났으니 사용 토큰은 기록한다.
9. **값 검증은 서버, 내용 확인은 사용자**: 형식이 맞아도 내용이 맞다는 보장은 없다. 서버는 전화번호와 이메일의 모양만 정리하고(틀린 값은 "칸 밖 글자"로 옮김), 내용은 사용자가 입력 화면에서 보고 고친다.
10. **오류와 비용**: AI 서비스의 실패 응답(4xx, 5xx)은 요금이 나지 않는다.
    - 연결 오류(`APIConnectionError`)와 응답 시간 초과는 요금이 났는지 알 수 없다. 응답을 읽다가 끊긴 경우도 연결 오류로 오기 때문이다.
    - SDK는 실패하면 기본 2번 다시 보내는데, 그러면 요금이 여러 번 날 수 있어 `max_retries=0`으로 껐다.
    - 다시 시도는 앱이 같은 사진을 다시 보내는 것으로 한다.

## 코드 예시

```python
import base64
import json
import anthropic

client = anthropic.Anthropic(api_key=api_key, max_retries=0, timeout=30)

SCHEMA = {  # 한 글자 키. 모든 키를 꼭 넣게 하고 다른 키는 막는다
    "type": "object",
    "properties": {
        "n": {"type": "string"},                          # 이름
        "p": {"type": "array", "items": {"type": "string"}},  # 전화번호 목록
        "h": {"type": "string"},                          # 펜으로 쓴 글씨
        # ... 회사, 부서, 직함, 이메일, 주소, 웹사이트, 칸 밖 글자
    },
    "required": ["n", "p", "h"],
    "additionalProperties": False,
}

def read_card(jpeg: bytes) -> dict:
    response = client.messages.create(
        model="claude-haiku-5-5",
        max_tokens=800,
        # 고정 지시문(약 700토큰)에 캐시 표시. 5분 안의 다음 호출은 10분의 1 값으로 읽는다
        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        messages=[{
            "role": "user",
            "content": [{"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg",
                "data": base64.standard_b64encode(jpeg).decode()}}],
        }],
        thinking={"type": "disabled"},
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    if response.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"인식 실패: {response.stop_reason}")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)
```

이 코드는 인프라 계층에 둔다. 응용 계층은 "명함 읽기" 인터페이스(`Recognizer`)만 알고, 어떤 AI 서비스인지는 모른다.

이 SDK 함수는 응답이 올 때까지 기다리는 방식이다. FastAPI의 `async def` 안에서 그대로 부르면 그동안 서버가 다른 요청을 못 받는다. 이 프로젝트는 `run_in_threadpool`로 별도 스레드에서 부른다.

## 요금 계산 예 (실측 한 장, 긴 변 1024)

| 항목 | 토큰 | 단가(100만 토큰당) | 비용 |
|---|---|---|---|
| 입력(사진) | 859 | 0.10달러 | 85.9마이크로달러 |
| 캐시 읽기(지시문) | 686 | 0.01달러 | 6.9마이크로달러 |
| 출력 | 173 | 0.50달러 | 86.5마이크로달러 |
| 합계 | | | 약 180마이크로달러(약 0.25원) |

## 더 볼 공식 문서

- [사진 입력](https://platform.claude.com/docs/en/build-with-claude/vision)
- [형식 강제 출력](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- [프롬프트 캐시](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- [모델과 요금](https://platform.claude.com/docs/en/about-claude/pricing)
- [기술 결정 기록: 명함 인식](../decisions/003-card-recognition.md)
