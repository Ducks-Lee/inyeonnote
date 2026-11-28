"""이 컴퓨터의 그래픽 카드로 녹음을 글로 바꾸는 부품(faster-whisper). 개발과 시험용이다.

faster-whisper는 선택 의존성 그룹(local-ai)에 있어 운영 이미지에는 없다. 그래서 처음 쓸 때 불러온다.
모델은 처음 글로 바꿀 때 한 번 올리고 계속 쓴다(올리는 데 몇 초 걸린다).
"""

import os
import sys
import threading
from pathlib import Path
from typing import Any

from namecard_server.recordings.domain import Transcript


def _add_cuda_dll_dirs() -> None:
    """윈도우에서 pip로 받은 CUDA 라이브러리(nvidia-cublas 등)의 DLL 폴더를 찾을 수 있게 한다."""
    if sys.platform != "win32":
        return
    try:
        import nvidia  # type: ignore[import-not-found]
    except ImportError:
        return
    for base in getattr(nvidia, "__path__", []):
        for bin_dir in Path(base).glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


def _decode(audio: Path) -> Any:
    """녹음을 16kHz 한 채널 float32 배열로 읽는다.

    faster-whisper 1.2의 자체 읽기는 av 15 이상에서 없어진 옵션을 써서 실패한다. 그래서 여기서 직접 읽어 배열로 넘긴다.
    """
    import av
    import numpy as np

    chunks = []
    with av.open(str(audio)) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


class WhisperSpeechToText:
    def __init__(self, model: str, device: str, compute_type: str, *, language: str = "ko"):
        self._model_name = model
        self._device = device
        self._compute_type = compute_type
        self._language = language
        self._model: Any = None
        self._lock = threading.Lock()

    def check_installed(self) -> None:
        """서버를 켤 때 부른다. 선택 의존성이 없으면 바로 알 수 있게 실패한다."""
        try:
            import faster_whisper  # noqa: F401
        except ImportError as e:
            raise RuntimeError(
                "NAMECARD_SPEECH_PROVIDER=local에는 faster-whisper가 필요합니다. "
                "서버를 `uv run --group local-ai uvicorn ...`으로 켜 주세요"
            ) from e

    def _loaded(self) -> Any:
        with self._lock:
            if self._model is None:
                _add_cuda_dll_dirs()
                from faster_whisper import WhisperModel

                self._model = WhisperModel(self._model_name, device=self._device, compute_type=self._compute_type)
            return self._model

    def transcribe(self, audio: Path) -> Transcript:
        model = self._loaded()
        # vad_filter: 말이 없는 구간을 건너뛰어 빠르고, 조용한 구간에서 없는 말을 지어내는 일을 줄인다
        segments, info = model.transcribe(
            _decode(audio), language=self._language, vad_filter=True, beam_size=5, condition_on_previous_text=False
        )
        lines = [s.text.strip() for s in segments if s.text.strip() and is_real_speech(s.no_speech_prob, s.avg_logprob)]
        return Transcript(text="\n".join(lines), duration_seconds=float(info.duration))


# Whisper가 "말이 없다"고 볼 확률이 높고 받아 적은 글의 확신도도 낮으면 버린다(Whisper 기본 기준값).
# 폰이 소리를 거의 못 들은 녹음에서 "아멘" 같은 없는 말을 지어내는 일을 막는다
NO_SPEECH_THRESHOLD = 0.6
LOGPROB_THRESHOLD = -1.0


def is_real_speech(no_speech_prob: float, avg_logprob: float) -> bool:
    return not (no_speech_prob > NO_SPEECH_THRESHOLD and avg_logprob < LOGPROB_THRESHOLD)
