"""서버 프로세스 안에서 도는 작업 실행기. 작업 스레드 하나가 맡은 순서대로 하나씩 처리한다.

그래픽 카드 메모리(8GB)에 음성 인식 모델과 요약 모델을 동시에 올리지 않기 위해 하나씩 돌린다.
서버가 꺼지면 남은 작업은 사라진다. 다시 켤 때 처리 중이던 기록을 실패로 바꾼다(RecordingService.recover_interrupted).
"""

import logging
import queue
import threading
from collections.abc import Callable

logger = logging.getLogger("uvicorn.error")


class ThreadJobRunner:
    def __init__(self) -> None:
        self._queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def submit(self, job: Callable[[], None]) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, name="recording-jobs", daemon=True)
                self._thread.start()
        self._queue.put(job)

    def _work(self) -> None:
        while True:
            job = self._queue.get()
            try:
                job()
            except Exception:
                logger.exception("녹음 처리 작업이 예외로 끝났습니다")
            finally:
                self._queue.task_done()
