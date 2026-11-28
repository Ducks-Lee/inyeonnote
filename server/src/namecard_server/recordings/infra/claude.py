"""Claude API로 회의 글을 요약하는 부품(출시용, 결정 기록 009). 공식 anthropic 파이썬 SDK를 쓴다.

명함 인식(cards/infra/claude.py)과 같은 방식을 따른다.
- 가장 싼 모델(claude-haiku-5-5). 생각(thinking)은 끄고 노력 수준(effort)은 low.
- SDK 자동 재시도는 끈다(max_retries=0). 다시 시도는 사용자가 [요약 다시 하기]로 한다. 시간 제한은 설정값.
- 하이쿠 5.5는 요청이 10만 토큰을 넘으면 값이 5배가 된다. 그래서 한 번에 넣는 글을 chunk_chars로 제한하고,
  더 긴 회의는 응용 계층이 나눠 요약한 뒤 합친다. 한국어는 1글자에 약 1.447토큰(토큰 집계 API로 잼)이라
  6만 글자는 약 8만 7천 토큰이다.
"""

import logging
import math

import anthropic

from namecard_server.recordings.infra.ollama import SUMMARY_FORMAT, SYSTEM

logger = logging.getLogger("uvicorn.error")

# 백만 토큰당 값(달러). claude-api 스킬 문서(SKILL.md 모델 표)에서 확인한 값. 10만 토큰 이하 요청 기준
PRICES = {"claude-haiku-5-5": (0.10, 0.50)}


class SummaryRefused(RuntimeError):
    """모델이 요약을 거절했거나(refusal) 답이 잘렸다(max_tokens)."""


class ClaudeSummarizer:
    chunk_chars = 60_000

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "claude-haiku-5-5",
        timeout_seconds: float = 120.0,
        max_tokens: int = 4000,
        client: anthropic.Anthropic | None = None,
    ):
        if model not in PRICES:
            raise ValueError(f"값을 모르는 모델입니다: {model}. PRICES에 추가해야 비용을 기록할 수 있습니다")
        self.model = model
        self._max_tokens = max_tokens
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=timeout_seconds, max_retries=0)

    def summarize(self, transcript: str, title: str) -> str:
        return self._ask(f"회의 제목: {title}\n\n회의 내용(받아 적은 글):\n{transcript}\n\n{SUMMARY_FORMAT}")

    def merge(self, notes: list[str], title: str) -> str:
        joined = "\n\n---\n\n".join(notes)
        return self._ask(
            f"회의 제목: {title}\n\n긴 회의를 부분별로 요약한 글입니다. 겹치는 내용은 합치고 하나의 요약으로 정리하세요.\n\n"
            f"{joined}\n\n{SUMMARY_FORMAT}"
        )

    def max_cost_micro_usd(self, chars: int) -> int:
        """호출 한 번의 최대 비용. 입력은 1글자 1.5토큰(잰 값 1.447에 여유)에 지시문 몫 1,500토큰, 출력은 최대 길이로 센다."""
        price_in, price_out = PRICES[self.model]
        return math.ceil((math.ceil(chars * 1.5) + 1500) * price_in + self._max_tokens * price_out)

    def request_params(self, prompt: str) -> dict:
        """보낼 요청. 테스트가 모양을 확인할 수 있게 따로 둔다. 샘플링 값과 미리 채운 답은 보내지 않는다(하이쿠 5.5에서 400)."""
        return {
            "model": self.model,
            "max_tokens": self._max_tokens,
            "system": SYSTEM,
            "messages": [{"role": "user", "content": prompt}],
            "thinking": {"type": "disabled"},
            "output_config": {"effort": "low"},
        }

    def _ask(self, prompt: str) -> str:
        # 시간 초과, 연결 실패, 실패 응답은 SDK 예외 그대로 올린다. 응용 계층이 "요약 실패"로 저장한다
        response = self._client.messages.create(**self.request_params(prompt))
        u = response.usage
        price_in, price_out = PRICES[self.model]
        cost = (u.input_tokens or 0) * price_in + (u.output_tokens or 0) * price_out  # 마이크로달러
        logger.info(
            "회의 요약: 모델 %s, 끝난 이유 %s, 입력 %d, 출력 %d, 비용 약 %d마이크로달러",
            self.model, response.stop_reason, u.input_tokens or 0, u.output_tokens or 0, round(cost),
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            raise SummaryRefused(f"요약을 받지 못했습니다({response.stop_reason})")
        text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text").strip()
        if not text:
            raise SummaryRefused("요약 모델이 빈 답을 돌려줬습니다")
        return text
