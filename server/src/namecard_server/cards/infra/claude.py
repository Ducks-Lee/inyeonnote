"""Claude API로 명함 사진을 읽는 인식기. 공식 anthropic 파이썬 SDK를 쓴다.

요금을 줄이는 방법(자세한 근거와 실측은 docs/decisions/003-card-recognition.md):
1. 가장 싼 모델(claude-haiku-5-5)을 쓴다.
2. 사진을 긴 변 상한(기본 1024픽셀)으로 줄이고 JPEG로 다시 압축한다. 사진 토큰은 넓이에 비례한다.
3. 생각(thinking)을 끄고 노력 수준(effort)을 low로 둔다. 생각 토큰도 출력 요금이다.
4. 응답 형식(JSON 스키마)을 정해 필요한 칸만 짧은 키로 받고, 출력 상한(max_tokens)을 작게 둔다. 형식이 보장돼
   다시 묻는 일이 없다.
5. 고정 지시문에 캐시 표시를 단다. 단, 하이쿠 5.5는 앞부분이 512토큰 이상이어야 캐시된다. 지시문을 억지로
   늘리지 않았으므로 실제로 캐시되는지는 응답의 캐시 토큰 수로 확인한다(기록에 남긴다).
6. 같은 사진을 다시 보내면 응용 계층이 이전 결과를 돌려준다(이 인식기를 부르지 않음).

배치 API(50% 할인)는 쓰지 않는다. 사용자가 촬영 직후 결과를 기다리는데 배치는 결과가 늦게(최대 24시간) 온다.
"""

import base64
import io
import json
import logging

import anthropic
from PIL import Image, ImageOps, UnidentifiedImageError

from namecard_server.cards.domain import (
    ModelPrice,
    RecognitionOutcome,
    ScanImageInvalid,
    ScanStatus,
    TokenUsage,
    clean_reading,
    cost_micro_usd,
)

logger = logging.getLogger("uvicorn.error")

# 백만 토큰당 값(달러). claude-api 스킬 문서(shared/models.md, model-migration.md)에서 확인한 값.
# 하이쿠 5.5는 요청이 10만 토큰 이하일 때의 값이다(명함 한 장은 수천 토큰). 캐시 읽기 배수는 모델마다 다르다.
PRICES: dict[str, ModelPrice] = {
    "claude-haiku-5-5": ModelPrice(0.10, 0.50, cache_read_multiplier=0.1),
    "claude-sonnet-5-5": ModelPrice(2.0, 10.0, cache_read_multiplier=0.05),
    "claude-opus-5-5": ModelPrice(4.0, 20.0, cache_read_multiplier=0.05),
}

# 응답 키는 짧게 둔다(출력 토큰을 줄인다). 응답을 읽을 때 명함 칸 이름으로 바꾼다.
_KEYS = {
    "n": "name",
    "c": "company",
    "d": "department",
    "t": "title",
    "p": "phones",
    "e": "email",
    "a": "address",
    "w": "website",
    "h": "handwriting",
    "x": "other",
}
SCHEMA = {
    "type": "object",
    "properties": {
        **{k: {"type": "string"} for k in "ncdteawhx"},
        "p": {"type": "array", "items": {"type": "string"}},
    },
    "required": list(_KEYS),
    "additionalProperties": False,
}

# 고정 지시문. 바꾸면 캐시가 처음부터 다시 만들어진다. 날짜처럼 매번 바뀌는 값을 넣지 않는다.
SYSTEM_PROMPT = """You read a photo of one business card (mostly Korean) and fill a JSON object.
Copy text exactly as written. Do not translate, guess, or fix spelling. Use "" (or [] for p) when absent.
n: person's name. If the card shows the name in two languages, use the Korean one and put the other in x.
c: company or organization. d: department or team. t: job title or position.
p: phone numbers (mobile, office, direct line) as printed, without labels like M. or T. Never include fax.
e: email address. w: website. a: postal address on one line.
h: everything written by hand with a pen (dates, places, notes, numbers), transcribed as written. Keep line breaks. Printed text never goes in h, and handwriting never goes in other fields.
x: other printed details that fit no field above (fax, second email, SNS, name in another language), one per line. Skip slogans and logos."""

# 사진을 다시 압축할 때의 JPEG 품질. 글자가 뭉개지지 않는 선에서 낮춘다
_JPEG_QUALITY = 85
# 압축 폭탄(작은 파일이 거대한 그림으로 풀리는 사진)을 막는 픽셀 수 상한
_MAX_PIXELS = 40_000_000
# 지시문과 응답 형식이 차지하는 입력 토큰의 넉넉한 어림. 최대 비용을 잡는 데만 쓴다
_PROMPT_TOKENS_ALLOWANCE = 2000


class ClaudeCardRecognizer:
    def __init__(
        self,
        api_key: str,
        *,
        model: str = "claude-haiku-5-5",
        max_image_edge: int = 1024,
        timeout_seconds: float = 30.0,
        max_tokens: int = 800,
        client: anthropic.Anthropic | None = None,
    ):
        if model not in PRICES:
            raise ValueError(f"값을 모르는 모델입니다: {model}. PRICES에 추가해야 비용을 계산할 수 있습니다")
        self.model = model
        self.price = PRICES[model]
        self._max_edge = max_image_edge
        self._max_tokens = max_tokens
        # SDK 자동 재시도는 끈다. 예산 예약 한 번에 실제 호출도 한 번이어야 한다(재시도가 요금을 또 낼 수 있다).
        # 다시 시도는 앱이 같은 사진을 다시 보내는 것으로 한다
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=timeout_seconds, max_retries=0)

    def max_cost_micro_usd(self) -> int:
        # 정사각형 사진(가장 넓음)을 28×28 칸당 1토큰으로 어림하고, 입력 전체를 캐시 쓰기 값(가장 비쌈)으로 센다
        image_tokens = (self._max_edge * self._max_edge) // (28 * 28) + 1
        worst = TokenUsage(cache_write_tokens=image_tokens + _PROMPT_TOKENS_ALLOWANCE, output_tokens=self._max_tokens)
        return cost_micro_usd(worst, self.price)

    def prepare(self, image: bytes, media_type: str) -> tuple[bytes, str]:
        return shrink_image(image, media_type, self._max_edge)

    def request_params(self, image: bytes, media_type: str) -> dict:
        """보낼 요청. 테스트가 모양을 확인할 수 있게 따로 둔다. 샘플링 값(temperature 등)과 미리 채운 답은 보내지 않는다
        (하이쿠 5.5에서 400 오류)."""
        return {
            "model": self.model,
            "max_tokens": self._max_tokens,
            "system": [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": base64.standard_b64encode(image).decode("ascii"),
                            },
                        }
                    ],
                }
            ],
            "thinking": {"type": "disabled"},
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        }

    def recognize(self, image: bytes, media_type: str) -> RecognitionOutcome:
        try:
            response = self._client.messages.create(**self.request_params(image, media_type))
        except anthropic.APITimeoutError:
            # 요청이 닿았는지, 요금이 났는지 모른다. 운영 예산은 최대 비용으로, 사용자 한도는 돌려준다(사용자 탓이 아님)
            logger.warning("명함 인식: 응답 시간 초과")
            return RecognitionOutcome(ScanStatus.FAILED, error_code="timeout", refund_count=True)
        except anthropic.APIConnectionError:
            # 응답을 읽다가 끊긴 경우도 여기로 온다(요청은 이미 닿았을 수 있다). 시간 초과와 같은 규칙
            logger.warning("명함 인식: 연결 실패")
            return RecognitionOutcome(ScanStatus.FAILED, error_code="connection", refund_count=True)
        except anthropic.APIStatusError as e:
            # 실패 응답(4xx, 5xx)에는 요금이 나지 않는다. 키가 틀렸으면(401) 운영자가 알아야 하므로 로그에 남긴다
            logger.warning("명함 인식: API 오류 %s (request-id %s)", e.status_code, getattr(e, "request_id", None))
            return RecognitionOutcome(
                ScanStatus.FAILED, error_code=f"api_{e.status_code}", may_be_billed=False, refund_count=True
            )
        return self._outcome(response)

    def _outcome(self, response) -> RecognitionOutcome:
        u = response.usage
        usage = TokenUsage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", None) or 0,
            cache_read_tokens=getattr(u, "cache_read_input_tokens", None) or 0,
        )
        logger.info(
            "명함 인식: 모델 %s, 끝난 이유 %s, 입력 %d, 캐시 쓰기 %d, 캐시 읽기 %d, 출력 %d, 비용 %d마이크로달러",
            self.model,
            response.stop_reason,
            usage.input_tokens,
            usage.cache_write_tokens,
            usage.cache_read_tokens,
            usage.output_tokens,
            cost_micro_usd(usage, self.price),
        )
        if response.stop_reason == "refusal":
            return RecognitionOutcome(ScanStatus.REFUSED, usage=usage, error_code="refusal")
        if response.stop_reason == "max_tokens":
            return RecognitionOutcome(ScanStatus.TRUNCATED, usage=usage, error_code="max_tokens")
        text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), None)
        try:
            raw = json.loads(text) if text else None
        except json.JSONDecodeError:
            raw = None
        if not isinstance(raw, dict):
            return RecognitionOutcome(ScanStatus.FAILED, usage=usage, error_code="bad_output")
        reading = clean_reading({full: raw.get(short) for short, full in _KEYS.items()})
        return RecognitionOutcome(ScanStatus.DONE, reading=reading, usage=usage)


def shrink_image(image: bytes, media_type: str, max_edge: int) -> tuple[bytes, str]:
    """긴 변이 max_edge를 넘으면 줄이고 JPEG로 다시 압축한다. 이미 작은 JPEG면 그대로 둔다.

    폰이 찍은 방향 정보(EXIF)를 반영해 바로 세운다. 다시 압축하면 위치 같은 메타데이터도 빠진다.
    """
    try:
        with Image.open(io.BytesIO(image)) as opened:
            width, height = opened.size
            if width * height > _MAX_PIXELS:
                raise ScanImageInvalid("image_too_large", "사진의 픽셀 수가 너무 많습니다")
            opened.load()  # 끝까지 풀어 본다. 망가진 파일을 그대로 AI에 보내지 않게
            needs_resize = max(width, height) > max_edge
            if not needs_resize and media_type == "image/jpeg" and not _has_orientation(opened):
                return image, media_type
            picture = ImageOps.exif_transpose(opened).convert("RGB")
            if needs_resize:
                picture.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            picture.save(out, format="JPEG", quality=_JPEG_QUALITY, optimize=True)
            return out.getvalue(), "image/jpeg"
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise ScanImageInvalid("unsupported_image", "사진을 읽을 수 없습니다") from e


def _has_orientation(picture: Image.Image) -> bool:
    try:
        return picture.getexif().get(0x0112, 1) not in (1, None)
    except Exception:
        return False
