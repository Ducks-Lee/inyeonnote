"""PostgreSQL 연결 풀과 트랜잭션. 여러 모듈의 저장소가 이 객체를 함께 쓴다.

주소 함수가 동기 함수(def)라서 FastAPI가 별도 스레드에서 돌린다. 그래서 동기 드라이버를 써도
이벤트 루프를 막지 않는다. 연결은 연결 풀에서 빌려 쓰고 돌려준다.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from psycopg import Connection, IsolationLevel
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def describe_database(url: str) -> str:
    """로그에 남길 접속 대상(서버와 데이터베이스 이름). 비밀번호 같은 다른 값은 넣지 않는다."""
    try:
        params = conninfo_to_dict(url)
    except Exception:
        return "(접속 주소를 읽지 못함)"
    host = params.get("host") or "localhost"
    port = params.get("port")
    target = f"{host}:{port}" if port else str(host)
    return f"{target}/{params.get('dbname', '')}"


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_LOOPBACK_ADDRS = {"127.0.0.1", "::1"}


def is_local_database(url: str) -> bool:
    """접속 주소가 이 PC의 DB만 가리키는지. 판단이 애매하면 이 PC가 아닌 것으로 본다(안전한 쪽).

    libpq의 모든 규칙을 다시 구현하지 않고, 개발 환경에서 쓰는 단순한 주소만 통과시킨다.
    - 읽지 못하는 주소, 서비스 파일(service, PGSERVICE)로 대상을 정하는 주소는 거부한다.
    - hostaddr를 적었으면(빈 값 포함) 모든 항목이 루프백 숫자 주소(127.0.0.1, ::1)여야 한다.
      hostaddr를 적지 않았으면 PGHOSTADDR 환경 변수를 같은 규칙으로 본다.
    - 그다음 host(없으면 PGHOST, 그것도 없으면 localhost)의 모든 항목이 localhost, 127.0.0.1, ::1이거나
      "/"로 시작하는 유닉스 소켓 경로여야 한다. 대소문자는 구분하지 않는다.
    """
    try:
        params = conninfo_to_dict(url)
    except Exception:
        return False
    if "service" in params or os.environ.get("PGSERVICE"):
        return False
    hostaddr = params["hostaddr"] if "hostaddr" in params else os.environ.get("PGHOSTADDR")
    if hostaddr is not None:
        # libpq는 hostaddr가 있으면 host 대신 그 주소로 접속한다. 빈 항목은 host로 돌아가는 등 해석이 갈려 거부한다
        return all(a.strip() in _LOOPBACK_ADDRS for a in str(hostaddr).split(","))
    hosts = str(params.get("host") or os.environ.get("PGHOST") or "localhost")
    return all(h.strip().lower() in _LOCAL_HOSTS or h.strip().startswith("/") for h in hosts.split(","))


def is_readable_database_url(url: str) -> bool:
    """접속 주소를 읽을 수 있는지. 잘못된 주소를 연결 풀에 넘기면 드라이버 오류 로그에 주소 원문이 남을 수 있다."""
    try:
        conninfo_to_dict(url)
    except Exception:
        return False
    return True


def _configure(conn: Connection) -> None:
    # 시각은 UTC로 주고받는다. 서버 설정 시간대에 따라 돌려받는 값이 달라지지 않게 하기 위해서다.
    # 격리 수준은 READ COMMITTED로 고정한다. 같은 요청 번호가 동시에 왔을 때 나중 요청이
    # 앞 요청이 남긴 기록을 읽을 수 있어야 해서다(더 엄격한 수준이면 직렬화 오류가 난다).
    conn.isolation_level = IsolationLevel.READ_COMMITTED
    conn.execute("SET TIME ZONE 'UTC'")
    conn.commit()


class PostgresDatabase:
    """연결 풀과 트랜잭션. 같은 요청 안의 저장소들이 한 연결을 함께 쓰게 한다."""

    def __init__(self, url: str, min_size: int = 1, max_size: int = 10):
        self._pool = ConnectionPool(
            url,
            min_size=min_size,
            max_size=max_size,
            open=False,
            kwargs={"row_factory": dict_row},
            configure=_configure,
        )
        # 지금 스레드가 트랜잭션 안에 있으면 그 연결. 저장소들이 같은 연결을 쓰게 한다.
        self._current: ContextVar[Connection | None] = ContextVar("namecard_pg_conn", default=None)

    def open(self) -> None:
        # 접속할 수 없으면 여기서 실패해 서버가 뜨지 않는다
        self._pool.open(wait=True, timeout=10)

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """이 안에서 부른 저장소 작업을 한 트랜잭션으로 묶는다. 예외가 나면 모두 되돌린다."""
        if self._current.get() is not None:  # 이미 트랜잭션 안이면 그대로 합류
            yield
            return
        with self._pool.connection() as conn:  # 블록이 끝나면 커밋, 예외면 되돌림
            token = self._current.set(conn)
            try:
                yield
            finally:
                self._current.reset(token)

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        current = self._current.get()
        if current is not None:
            yield current
            return
        with self._pool.connection() as conn:
            yield conn
