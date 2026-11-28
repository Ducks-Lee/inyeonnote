"""회의 녹음 설정. 환경 변수(또는 .env)에서 읽는다. 기본값은 모두 꺼짐이라, 켜지 않으면 녹음 주소는 503이다.

- NAMECARD_SPEECH_PROVIDER: 녹음을 글로 바꾸는 부품. local(이 컴퓨터의 faster-whisper) 또는 none. 기본 none.
  local을 쓰려면 서버를 `uv run --group local-ai ...`로 켜야 한다(GPU 라이브러리가 그 그룹에 있다).
- NAMECARD_SUMMARY_PROVIDER: 요약 부품. auto, claude(Claude API), ollama(이 컴퓨터의 Ollama), none 중 하나.
  기본 auto: 운영(production)이면 claude, 그 밖은 ollama. 음성 인식이 꺼져 있으면 요약도 쓰이지 않는다.
  claude인데 NAMECARD_ANTHROPIC_API_KEY가 없으면 요약만 꺼진다(전체 글만 남는다).
- NAMECARD_ANTHROPIC_API_KEY: Claude API 키(명함 인식과 같은 값). 값은 로그와 응답에 넣지 않는다.
- NAMECARD_SUMMARY_MODEL: Claude 요약 모델. 기본 claude-haiku-5-5(결정 기록 009).
- NAMECARD_SUMMARY_TIMEOUT_SECONDS: Claude 응답을 기다리는 최대 시간(초). 기본 120.
- NAMECARD_WHISPER_MODEL: faster-whisper 모델 이름. 기본 large-v3-turbo. 처음 쓸 때 내려받는다(약 1.6GB).
- NAMECARD_WHISPER_DEVICE: cuda 또는 cpu. 기본 cuda.
- NAMECARD_WHISPER_COMPUTE_TYPE: 계산 정밀도. 기본 int8_float16(8GB 그래픽 카드에 맞춤).
- NAMECARD_OLLAMA_URL: Ollama 주소. 기본 http://127.0.0.1:11434
- NAMECARD_OLLAMA_MODEL: 로컬 요약 모델. 기본 exaone3.5:7.8b. 비상업 라이선스(EXAONE AI Model License 1.1 NC)라
  개발 시험에만 쓴다. 출시에는 claude를 쓴다.
- NAMECARD_RECORDING_DIR: 녹음 파일을 잠깐 둘 폴더. 비우면 시스템 임시 폴더 아래 namecard-recordings.
- NAMECARD_RECORDING_MAX_MB: 녹음 한 건의 최대 크기(MB). 기본 60(32kbps로 3시간이면 약 43MB).
- NAMECARD_RECORDING_STORAGE: 앱이 녹음 파일을 직접 올리는 저장소. local(이 서버의 디스크, 개발용) 또는
  gcs(Google Cloud Storage, 운영용). 기본 local. 운영(Cloud Run)은 요청 크기가 32MiB로 막혀 있어 gcs를 써야 한다.
- NAMECARD_RECORDING_BUCKET: gcs일 때 버킷 이름.
- NAMECARD_RECORDING_SIGNER_EMAIL: gcs일 때 서명 주소를 만들 서비스 계정 주소(Cloud Run 서버의 서비스 계정).
  비우면 서버의 자격 증명 파일로 서명한다(비밀 키가 있는 로컬 자격 증명일 때만 된다).
- NAMECARD_RECORDING_UPLOAD_SECRET: local일 때 올리기 표를 서명할 비밀 값. 비우면 서버를 켤 때마다 새로 만든다.
- NAMECARD_RECORDING_UPLOAD_BASE_URL: local일 때 앱에 줄 올리기 주소의 앞부분(예: http://localhost:8000).
  비우면 요청이 온 서버 주소를 쓴다.
"""

import tempfile
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class RecordingSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NAMECARD_", env_file=".env", extra="ignore")

    speech_provider: Literal["local", "none"] = "none"
    summary_provider: Literal["auto", "claude", "ollama", "none"] = "auto"
    anthropic_api_key: SecretStr = SecretStr("")
    summary_model: str = "claude-haiku-5-5"
    summary_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    whisper_model: str = "large-v3-turbo"
    whisper_device: Literal["cuda", "cpu"] = "cuda"
    whisper_compute_type: str = "int8_float16"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "exaone3.5:7.8b"
    ollama_timeout_seconds: float = Field(default=900, gt=0, le=3600)
    recording_dir: str = ""
    recording_max_mb: int = Field(default=60, ge=1, le=1024)
    recording_storage: Literal["local", "gcs"] = "local"
    recording_bucket: str = ""
    recording_signer_email: str = ""
    recording_upload_secret: SecretStr = SecretStr("")
    recording_upload_base_url: str = ""

    def api_key(self) -> str | None:
        value = self.anthropic_api_key.get_secret_value().strip()
        return value or None

    def resolved_summary_provider(self, production: bool) -> str:
        if self.summary_provider == "auto":
            return "claude" if production else "ollama"
        return self.summary_provider

    def directory(self) -> Path:
        return Path(self.recording_dir) if self.recording_dir else Path(tempfile.gettempdir()) / "namecard-recordings"

    def upload_directory(self) -> Path:
        """local 저장소에서 앱이 올린 녹음 파일을 둘 폴더."""
        return self.directory() / "uploads"

    def max_bytes(self) -> int:
        return self.recording_max_mb * 1024 * 1024
