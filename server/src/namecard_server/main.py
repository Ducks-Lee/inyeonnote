"""앱 조립. uvicorn은 여기의 app을 띄운다."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from namecard_server import __version__, accounts, cards, exchanges, meetings, recordings, relations, usage
from namecard_server.shared.app_links import router as app_links_router
from namecard_server.shared.config import Settings, check_startup
from namecard_server.shared.db import PostgresDatabase, describe_database
from namecard_server.shared.errors import install_error_handlers
from namecard_server.shared.health import router as health_router
from namecard_server.shared.log_privacy import install_access_log_masking
from namecard_server.shared.rate_limit import RateLimiter, RateLimitMiddleware

logger = logging.getLogger("uvicorn.error")


SCAN_PURGE_INTERVAL_SECONDS = 600


async def _purge_scan_readings(scan_service: cards.ScanService) -> None:
    while True:
        try:
            cleared = await run_in_threadpool(scan_service.purge_old_readings)
            if cleared:
                logger.info("명함 인식 결과 %d건을 비웠습니다", cleared)
        except Exception:
            logger.exception("명함 인식 결과 비우기 실패(다음 주기에 다시 함)")
        await asyncio.sleep(SCAN_PURGE_INTERVAL_SECONDS)


CLEANUP_INTERVAL_SECONDS = 3600

CleanupStep = tuple[str, Callable[[], int]]


def cleanup_steps(
    card_service: cards.CardService,
    account_service: accounts.AccountService,
    exchange_service: exchanges.ExchangeService | None = None,
    recording_service: recordings.RecordingService | None = None,
) -> list[CleanupStep]:
    """주기적으로 지울 오래된 기록. (이름, 지운 개수를 돌려주는 함수)."""
    steps: list[CleanupStep] = []
    if recording_service is not None:
        steps.append(("처리하다 남은 회의 녹음 파일", recording_service.purge_leftover_files))
    steps += [
        ("되돌리기 기한이 지난 합친 기록", card_service.purge_expired_merges),
        ("24시간 지난 처리한 요청 기록", card_service.purge_old_requests),
        ("기한이 지난 로그인 일회용 번호", account_service.purge_expired_nonces),
        ("유예 기간이 끝난 삭제 요청 계정", account_service.purge_due_deletions),
        ("보관 기간(1년)이 지난 삭제 계정 기록", account_service.purge_old_archives),
    ]
    if exchange_service is not None:
        steps.append(("기한이 지나고 30일 더 지난 명함 교환 요청", exchange_service.purge_old_requests))
    return steps


def run_cleanup(steps: list[CleanupStep]) -> dict[str, int | None]:
    """각 정리를 차례로 한다. 하나가 실패해도 나머지는 한다. 실패한 것은 None."""
    results: dict[str, int | None] = {}
    for name, step in steps:
        try:
            results[name] = step()
            if results[name]:
                logger.info("%s %d건을 지웠습니다", name, results[name])
        except Exception:
            results[name] = None
            logger.exception("%s 정리 실패(다음 주기에 다시 함)", name)
    return results


async def _cleanup_loop(steps: list[CleanupStep]) -> None:
    while True:
        await run_in_threadpool(run_cleanup, steps)
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)


def include_direct_recording_upload(app: FastAPI, production: bool) -> None:
    """예전 방식(녹음을 서버로 바로 올리기, POST /meetings/{회의 번호}/recording)은 개발·시험에서만 등록한다.
    운영에서는 이 POST가 없어 로그인이나 값 검사보다 먼저 405(허용 안 된 방식)가 난다. 앱은 저장소로 직접 올리는 방식만 쓴다."""
    if not production:
        app.include_router(recordings.direct_upload_router)


def create_app(
    settings: Settings | None = None,
    account_settings: accounts.AccountSettings | None = None,
    *,
    usage_settings: usage.UsageSettings | None = None,
    recognition_settings: cards.RecognitionSettings | None = None,
    recognizer=None,  # 테스트용 가짜 명함 인식기
    recording_settings: recordings.RecordingSettings | None = None,
    speech=None,  # 테스트용 가짜 음성 인식기
    summarizer=None,  # 테스트용 가짜 요약기
    audio_store=None,  # 테스트용 녹음 파일 보관소
    job_runner=None,  # 테스트용 작업 실행기
) -> FastAPI:
    install_access_log_masking()  # 접속 기록에 웹 명함 주소 값이 남지 않게
    settings = settings or Settings()
    account_settings = account_settings or accounts.AccountSettings()
    # 위험하거나 모자란 설정이면 여기서 멈춘다(uvicorn이 앱을 불러오는 단계에서 실패해 서버가 켜지지 않는다)
    check_startup(settings, google_client_ids=account_settings.client_id_list())
    production = settings.environment == "production"

    # 저장소 조립: 접속 주소가 있으면 PostgreSQL, 없으면 메모리
    db: PostgresDatabase | None = None
    if settings.database_url:
        db = PostgresDatabase(settings.database_url)
        storage = f"PostgreSQL {describe_database(settings.database_url)}"
    else:
        storage = "메모리(서버를 끄면 내용이 사라짐)"
    card_service = cards.create_card_service(db)
    meeting_service = meetings.create_meeting_service(db, card_service)
    # 명함을 합치거나 지울 때 회의 참석자 줄을 함께 다루도록, 회의 기록 창구를 명함 서비스에 붙인다
    card_service.attach_links(meeting_service)
    # 인맥 관리 기록(분류 연결, 연락 기록, 사람별 설정)도 명함 합치기·삭제·계정 삭제 때 함께 다룬다
    relation_service = relations.create_relation_service(db, card_service, meeting_service)
    card_service.attach_links(relation_service, "relations")
    usage_service = usage.create_usage_service(db, usage_settings)
    # API 키가 없으면 인식 기능만 꺼진다(인식 주소는 503). 서버는 켜진다
    scan_service = cards.create_scan_service(db, usage_service, recognition_settings, recognizer=recognizer)
    # 회의 녹음 요약. 설정에서 켜지 않으면 녹음 주소만 503이다
    recording_settings = recording_settings or recordings.RecordingSettings()
    recording_service = recordings.create_recording_service(
        db, meeting_service, usage_service, recording_settings,
        speech=speech, summarizer=summarizer, store=audio_store, runner=job_runner, production=production,
    )
    # 개발 환경에서만 X-Dev-User 시험 사용자를 받는다. 그 밖의 환경은 로그인 토큰만 받는다
    # 계정을 지울 때 각 모듈의 기록을 지우는 함수들. 명함 모듈은 명함을 잠근 뒤 회의 기록과 인맥 관리 기록까지 함께 지운다
    # 명함 교환: 승인하면 양쪽 명함 목록에 명함을 넣고(명함 창구) 연락 기록 "교환"을 남긴다(인맥 관리 창구)
    exchange_service = exchanges.create_exchange_service(db, card_service, relation_service)
    # 녹음 기록은 회의가 지워지기 전에(녹음 파일 번호를 알 수 있을 때) 지운다.
    # 내 전자명함과 교환 요청은 명함 목록과 따로 있으므로 계정 삭제 때 따로 지운다
    data_erasers = [
        scan_service.erase_owner,
        recording_service.erase_owner,
        exchange_service.erase_owner,
        card_service.erase_owner,
        usage_service.erase_owner,
    ]
    account_service = accounts.create_account_service(
        db,
        account_settings,
        dev_login=settings.environment == "dev",
        data_erasers=data_erasers,
        fingerprint_key=settings.account_fingerprint_key,
        usage_snapshot=usage_service.month_snapshot,
        usage_carry_over=usage_service.carry_over_month,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info("저장소: %s", storage)
        logger.info("명함 인식: %s", "켜짐" if scan_service.available else "꺼짐(NAMECARD_ANTHROPIC_API_KEY 없음)")
        logger.info(
            "회의 녹음: %s, 요약: %s",
            "켜짐" if recording_service.available else "꺼짐(NAMECARD_SPEECH_PROVIDER=none)",
            recording_service.summarizer_name,
        )
        if db is not None:
            await run_in_threadpool(db.open)  # 접속을 기다리는 동안 이벤트 루프를 막지 않게
        # 지난번에 처리하다 끊긴 녹음은 실패로 바꾼다(작업은 서버 프로세스 안에서만 돈다)
        interrupted = await run_in_threadpool(recording_service.recover_interrupted)
        if interrupted:
            logger.info("처리하다 끊긴 회의 녹음 %d건을 실패로 바꿨습니다", interrupted)
        # 1시간이 지난 명함 인식 결과(이름·연락처·손글씨)를 10분마다 비운다. 응답 경로와 떼어 둬서 비우기가 늦거나
        # 실패해도 인식 응답을 막지 않는다
        purge = asyncio.create_task(_purge_scan_readings(scan_service))
        # 오래된 합친 기록, 처리한 요청 기록, 로그인 일회용 번호, 유예 기간이 끝난 계정, 1년 지난 삭제 계정 기록을
        # 1시간마다 지운다
        cleanup = asyncio.create_task(
            _cleanup_loop(cleanup_steps(card_service, account_service, exchange_service, recording_service))
        )
        try:
            yield
        finally:
            for task in (purge, cleanup):
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            if db is not None:
                await run_in_threadpool(db.close)

    # 운영에서는 자동 API 문서(/docs, /redoc, /openapi.json)를 끈다. 모든 주소와 입력 모양을 공개하지 않기 위해서다
    app = FastAPI(
        title="인연노트 서버",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.rate_limiter = RateLimiter(settings.rate_limit_enabled, settings.trusted_proxy_hops)
    app.add_middleware(RateLimitMiddleware, limiter=app.state.rate_limiter)
    app.state.card_service = card_service
    app.state.scan_service = scan_service
    app.state.account_service = account_service
    app.state.account_web_client_id = account_settings.google_web_client_id.strip()
    app.state.account_deletion_days = (
        account_settings.account_deletion_grace_days, account_settings.deleted_account_retention_days,
    )
    app.state.meeting_service = meeting_service
    app.state.relation_service = relation_service
    app.state.exchange_service = exchange_service
    app.state.recording_service = recording_service
    app.state.recording_max_bytes = recording_settings.max_bytes()
    # 개발용 녹음 저장소면 이 서버가 앱의 녹음 파일을 직접 받는다(PUT /recording-uploads). 운영 저장소(gcs)면 None
    app.state.recording_local_uploads = recordings.local_upload_receiver(recording_service)
    install_error_handlers(app)
    cards.install_error_handlers(app)
    usage.install_error_handlers(app)
    accounts.install_error_handlers(app)
    meetings.install_error_handlers(app)
    relations.install_error_handlers(app)
    exchanges.install_error_handlers(app)
    recordings.install_error_handlers(app)
    app.include_router(health_router)
    app.include_router(app_links_router)
    app.include_router(cards.router)
    app.include_router(accounts.router)
    app.include_router(accounts.web_router)
    app.include_router(meetings.router)
    app.include_router(relations.router)
    app.include_router(exchanges.router)
    app.include_router(exchanges.web_router)
    app.include_router(recordings.router)
    app.include_router(recordings.upload_router)
    include_direct_recording_upload(app, production)
    return app


app = create_app()
