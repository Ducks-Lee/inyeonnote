"""회의 녹음 모듈의 공개 창구. 다른 모듈과 main.py는 여기에 내보낸 것만 쓴다.

회의 녹음을 글로 바꾸고 요약한다(결정 기록 009). 지금은 이 컴퓨터의 로컬 모델(faster-whisper, Ollama)로 먼저 만들었다.
회의 확인은 회의 기록 모듈의 공개 창구(MeetingService.title_of)로, 녹음 분량 한도는 사용량 모듈로 한다.

모듈 안의 계층: api.py(표현) → application.py(응용) → domain.py(도메인), infra/(인프라) → domain.py
"""

from namecard_server.meetings import MeetingService
from namecard_server.recordings.api import direct_upload_router, install_error_handlers, router, upload_router
from namecard_server.recordings.application import RecordingService
from namecard_server.recordings.domain import AudioStore, JobRunner, SpeechToText, Summarizer, UploadStore
from namecard_server.recordings.infra.claude import ClaudeSummarizer
from namecard_server.recordings.infra.files import LocalAudioStore
from namecard_server.recordings.infra.jobs import ThreadJobRunner
from namecard_server.recordings.infra.memory import InMemoryRecordingRepository
from namecard_server.recordings.infra.ollama import OllamaSummarizer
from namecard_server.recordings.infra.postgres import PostgresRecordingRepository
from namecard_server.recordings.infra.settings import RecordingSettings
from namecard_server.recordings.infra.uploads_gcs import GcsUploadStore
from namecard_server.recordings.infra.uploads_local import LocalUploadStore
from namecard_server.recordings.infra.whisper import WhisperSpeechToText
from namecard_server.shared.db import PostgresDatabase
from namecard_server.usage import UsageService

__all__ = [
    "RecordingService",
    "RecordingSettings",
    "create_recording_service",
    "direct_upload_router",
    "install_error_handlers",
    "local_upload_receiver",
    "router",
    "upload_router",
]


def create_recording_service(
    db: PostgresDatabase | None,
    meetings: MeetingService,
    usage: UsageService,
    settings: RecordingSettings | None = None,
    *,
    speech: SpeechToText | None = None,
    summarizer: Summarizer | None = None,
    store: AudioStore | None = None,
    runner: JobRunner | None = None,
    uploads: UploadStore | None = None,
    production: bool = False,
) -> RecordingService:
    """회의 녹음 서비스를 조립한다. 부품을 주면 그것을 쓴다(테스트용 가짜 부품).

    설정에서 음성 인식이 none이면 녹음 주소는 503, 요약이 none이면 전체 글만 남긴다.
    """
    settings = settings or RecordingSettings()
    if speech is None and settings.speech_provider == "local":
        whisper = WhisperSpeechToText(settings.whisper_model, settings.whisper_device, settings.whisper_compute_type)
        whisper.check_installed()
        speech = whisper
    if summarizer is None and speech is not None:
        provider = settings.resolved_summary_provider(production)
        if provider == "ollama":
            summarizer = OllamaSummarizer(
                settings.ollama_url, settings.ollama_model, timeout_seconds=settings.ollama_timeout_seconds
            )
        elif provider == "claude":
            key = settings.api_key()
            if key is not None:
                summarizer = ClaudeSummarizer(
                    key, model=settings.summary_model, timeout_seconds=settings.summary_timeout_seconds
                )
    repository = InMemoryRecordingRepository() if db is None else PostgresRecordingRepository(db)
    service = RecordingService(
        repository,
        store or LocalAudioStore(settings.directory()),
        meetings,
        usage,
        runner or ThreadJobRunner(),
        speech,
        summarizer,
        uploads=uploads or _upload_store(settings),
        max_upload_bytes=settings.max_bytes(),
    )
    # 회의를 지우면 그 녹음 기록과 남은 녹음 파일도 지운다(PostgreSQL은 표의 연결로도 지워진다)
    meetings.add_delete_listener(service.forget_meeting)
    return service


def _upload_store(settings: RecordingSettings) -> UploadStore:
    """앱이 녹음 파일을 직접 올리는 저장소. gcs는 운영(Cloud Storage), local은 이 서버의 디스크(개발용)."""
    if settings.recording_storage == "gcs":
        if not settings.recording_bucket:
            raise RuntimeError("NAMECARD_RECORDING_STORAGE=gcs에는 NAMECARD_RECORDING_BUCKET이 필요합니다")
        return GcsUploadStore(settings.recording_bucket, signer_email=settings.recording_signer_email)
    return LocalUploadStore(
        settings.upload_directory(),
        settings.recording_upload_base_url,
        settings.recording_upload_secret.get_secret_value(),
    )


def local_upload_receiver(service: RecordingService) -> LocalUploadStore | None:
    """개발용 저장소를 쓰면 그 저장소(PUT /recording-uploads가 받은 파일을 둔다). 운영 저장소면 None."""
    uploads = service.upload_store
    return uploads if isinstance(uploads, LocalUploadStore) else None
