"""이 컴퓨터의 Ollama로 회의 글을 요약하는 부품. 개발과 시험용이다(운영은 Claude로 바꿔 끼운다).

Ollama HTTP API(/api/chat)를 표준 라이브러리로 부른다. 응답은 한 번에 받는다(stream=false).
"""

import json
import urllib.request

SUMMARY_FORMAT = """다음 형식으로만 쓰세요. 해당 내용이 없으면 "없음"이라고 쓰세요.

## 핵심 결정
- (회의에서 정한 것)

## 할 일
- (누가) (무엇을). 회의에서 기한을 말했으면 괄호로 붙입니다. 말하지 않았으면 괄호를 쓰지 않습니다("기한 없음"도 쓰지 않습니다)

## 다음 일정
- (다음 회의나 약속 날짜와 내용)"""

SYSTEM = (
    "당신은 회의록을 정리하는 비서입니다. 음성 인식으로 받아 적은 회의 내용이 주어집니다. "
    "받아 적기 오류가 있을 수 있으니 문맥으로 바로잡되, 회의에 없는 내용은 절대 지어내지 마세요. "
    "핵심 결정에는 회의에서 합의하거나 정한 것만 적습니다. 의견, 주장, 질문, 상황 설명은 결정이 아닙니다. "
    "할 일에는 회의에서 누군가 맡기로 하거나 하겠다고 한 일만 적습니다. 요청이나 의견만 나온 것은 할 일이 아닙니다. "
    "날짜와 시각은 회의에서 말한 표현 그대로 씁니다(예: 다음 주 목요일). 말하지 않은 연도, 날짜, 기한을 붙이지 마세요. "
    "한국어로, 짧은 문장으로 씁니다."
)


class OllamaSummarizer:
    # 한 번에 넣을 글 길이(글자). 읽을 수 있는 양(8천 토큰)에 지시문과 답을 더해도 넘지 않게 잡았다
    chunk_chars = 6000

    def __init__(self, base_url: str, model: str, *, timeout_seconds: float = 900, context_tokens: int = 8192):
        self._url = base_url.rstrip("/") + "/api/chat"
        self._model = model
        self._timeout = timeout_seconds
        self._context = context_tokens

    def summarize(self, transcript: str, title: str) -> str:
        prompt = f"회의 제목: {title}\n\n회의 내용(받아 적은 글):\n{transcript}\n\n{SUMMARY_FORMAT}"
        return self._chat(prompt)

    def max_cost_micro_usd(self, chars: int) -> int:
        return 0  # 이 컴퓨터에서 도는 모델이라 요금이 없다

    def merge(self, notes: list[str], title: str) -> str:
        joined = "\n\n---\n\n".join(notes)
        prompt = (
            f"회의 제목: {title}\n\n긴 회의를 부분별로 요약한 글입니다. 겹치는 내용은 합치고 하나의 요약으로 정리하세요.\n\n"
            f"{joined}\n\n{SUMMARY_FORMAT}"
        )
        return self._chat(prompt)

    def _chat(self, prompt: str) -> str:
        body = {
            "model": self._model,
            "stream": False,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            "options": {"temperature": 0.2, "num_ctx": self._context},
        }
        request = urllib.request.Request(
            self._url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310 (설정의 로컬 주소)
            payload = json.loads(response.read().decode("utf-8"))
        text = (payload.get("message") or {}).get("content", "").strip()
        if not text:
            raise RuntimeError("요약 모델이 빈 답을 돌려줬습니다")
        return text
