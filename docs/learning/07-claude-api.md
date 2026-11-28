# Claude API로 명함 읽기

## 이 프로젝트에서 어디에 쓰나

서버가 명함 사진을 Claude API에 보내고, 이름·회사·연락처·손글씨 메모를 정해진 형식으로 받는다. 회의 글 요약에도 Claude API를 쓰는 안을 제안한 상태다(확정 전).

## 핵심 개념

1. **API 키는 서버에만**: 앱에 키를 넣으면 누구나 꺼내 쓸 수 있다. 앱은 우리 서버만 부른다.
2. **사진 입력**: 사진을 base64 문자열로 바꿔 메시지에 넣는다. 사진이 클수록 토큰(요금)이 늘어서, 명함 영역만 잘라 긴 변 1280픽셀 안팎으로 보낸다. `media_type`은 실제 사진 형식과 맞춘다(JPEG면 `image/jpeg`).
3. **형식 강제 출력**: Pydantic 모델로 원하는 형식을 정하고 `client.messages.parse()`를 부르면, 그 형식에 맞는 결과를 받는다.
4. **모델이 보는 것은 형식과 설명뿐**: 파이썬 주석은 모델에 전달되지 않는다. 항목마다 무엇을 넣을지는 `Field(description=...)`에 적어야 모델이 본다.
5. **종료 상태 확인**: 모델이 응답을 거절하면(`stop_reason`이 `"refusal"`) 또는 길이 한도에 걸리면(`"max_tokens"`) 결과가 없거나 잘린다. 이때 `parse()`가 형식 검증 오류를 먼저 낼 수도 있다. 어느 쪽이 먼저인지는 확인 필요라서, 아래 예시는 두 경우를 모두 처리한다.
6. **값 검증은 서버, 내용 확인은 사용자**: 형식이 맞아도 내용이 맞다는 보장은 없다. 서버는 전화번호와 이메일의 모양만 검증하고(도메인 계층), 내용은 사용자가 확인·수정 화면에서 보고 고친다.
7. **모델과 요금**: 모델이 생각하는 데 쓴 토큰도 출력 요금에 들어간다. 세 모델(Haiku 5.5, Sonnet 5.5, Opus 5.5)을 실제 명함으로 재서 고른다.

## 코드 예시

```python
import base64
import anthropic
import pydantic
from pydantic import BaseModel, Field

class CardFields(BaseModel):
    name: str
    company: str
    department: str
    title: str
    phones: list[str] = Field(description="명함에 인쇄된 전화번호. 펜으로 고쳐 쓴 번호는 넣지 않는다")
    email: str
    address: str
    website: str
    handwritten_memo: str = Field(
        description="펜으로 쓴 글씨 전체를 적힌 그대로. 만난 날짜·장소 같은 메모가 주로 들어간다. "
                    "펜으로 고쳐 쓴 전화번호도 여기에 둔다")

client = anthropic.Anthropic()  # API 키는 환경 변수 ANTHROPIC_API_KEY에서 읽는다

def read_card(image_bytes: bytes, model: str) -> CardFields:
    image_data = base64.standard_b64encode(image_bytes).decode("utf-8")
    try:
        response = client.messages.parse(
            model=model,                 # 측정 후 정한다
            max_tokens=16000,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {
                        "type": "base64", "media_type": "image/jpeg", "data": image_data}},
                    {"type": "text", "text":
                        "명함의 인쇄 글자를 항목별로 나누고, 펜으로 쓴 글씨는 "
                        "handwritten_memo에 넣어라. 없는 글자 항목은 빈 문자열, "
                        "전화번호가 없으면 빈 목록."},
                ],
            }],
            output_format=CardFields,
        )
    except pydantic.ValidationError as e:
        raise RuntimeError("인식 실패: 결과가 형식에 맞지 않음") from e
    if response.stop_reason in ("refusal", "max_tokens") or response.parsed_output is None:
        raise RuntimeError(f"인식 실패: {response.stop_reason}")
    return response.parsed_output
```

이 코드는 인프라 계층에 둔다. 응용 계층은 "명함 읽기" 인터페이스만 알고, 어떤 AI 서비스인지는 모른다. 인식에 실패하면 사진은 폰에 남기고 직접 입력 화면으로 넘긴다.

이 SDK 함수는 응답이 올 때까지 기다리는 방식이다. FastAPI의 `async def` 안에서 그대로 부르면 그동안 서버가 다른 요청을 못 받는다. 일반 `def` 경로 함수에서 부르거나 비동기 클라이언트(`anthropic.AsyncAnthropic`)를 쓴다.

## 더 볼 공식 문서

- [사진 입력](https://platform.claude.com/docs/en/build-with-claude/vision)
- [형식 강제 출력](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- [모델과 요금](https://platform.claude.com/docs/en/about-claude/pricing)
- [기술 결정 기록: 명함 인식](../decisions/003-card-recognition.md)
