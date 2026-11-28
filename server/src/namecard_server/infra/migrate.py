"""데이터베이스 구조 변경(마이그레이션) 적용.

migrations/ 폴더의 번호 붙은 SQL 파일을 번호 순서로, 아직 적용하지 않은 것만 실행한다.
파일 하나는 트랜잭션 하나로 돌고, 적용한 파일 이름은 schema_migrations 표에 남긴다.
이미 적용한 파일은 고치지 않는다. 바꿀 내용은 새 번호 파일로 추가한다.

실행: uv run python -m namecard_server.infra.migrate   (NAMECARD_DATABASE_URL 필요)
"""

import sys
from pathlib import Path

import psycopg

from namecard_server.config import Settings
from namecard_server.infra.postgres import describe_database

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
# 서버 여러 대가 동시에 적용하려 해도 하나만 돌게 하는 잠금 번호(임의의 고정값)
_LOCK_ID = 7_246_101


def migration_files() -> list[Path]:
    return sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))


def apply_migrations(url: str) -> list[str]:
    """적용하지 않은 파일을 적용하고 그 이름들을 돌려준다."""
    applied_now: list[str] = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (_LOCK_ID,))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
            for path in migration_files():
                if path.name in done:
                    continue
                with conn.transaction():
                    conn.execute(path.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
                applied_now.append(path.name)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_ID,))
    return applied_now


def main() -> int:
    url = Settings().database_url
    if not url:
        print("NAMECARD_DATABASE_URL이 없습니다.", file=sys.stderr)
        return 1
    applied = apply_migrations(url)
    print(f"{describe_database(url)}: 새로 적용 {len(applied)}개 {applied}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
