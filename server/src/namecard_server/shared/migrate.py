"""데이터베이스 구조 변경(마이그레이션) 적용.

각 모듈의 migrations/ 폴더(예: cards/migrations/)에 있는 번호 붙은 SQL 파일을 모아,
모듈과 상관없이 번호 하나의 순서로, 아직 적용하지 않은 것만 실행한다.
번호는 모든 모듈을 통틀어 겹치면 안 된다. 다른 모듈의 표를 참조하는 파일은 그 표를 만든 파일보다 큰 번호를 쓴다.
파일 하나는 트랜잭션 하나로 돌고, 적용한 파일 이름은 schema_migrations 표에 남긴다.
이미 적용한 파일은 고치지 않는다. 바꿀 내용은 새 번호 파일로 추가한다.

실행: uv run python -m namecard_server.shared.migrate   (NAMECARD_DATABASE_URL 필요)
"""

import sys
from pathlib import Path

import psycopg

from namecard_server.shared.config import Settings
from namecard_server.shared.db import describe_database

# 패키지 맨 위(namecard_server/). 모듈 이름을 import하지 않고 폴더만 훑는다(shared는 기능 모듈을 모른다).
PACKAGE_DIR = Path(__file__).resolve().parents[1]
# 서버 여러 대가 동시에 적용하려 해도 하나만 돌게 하는 잠금 번호(임의의 고정값)
_LOCK_ID = 7_246_101


class DuplicateMigrationNumber(Exception):
    pass


def migration_files(package_dir: Path = PACKAGE_DIR) -> list[Path]:
    """모든 모듈의 마이그레이션 파일을 번호 순서로. 번호가 겹치면 순서를 정할 수 없어 멈춘다.

    적용 기록(schema_migrations)에는 폴더 없이 파일 이름만 남는다. 그래서 파일을 다른 모듈 폴더로
    옮겨도 다시 적용하지 않는다. 같은 이름이 두 곳에 있으면 번호가 겹치므로 여기서 걸러진다.
    """
    files = sorted(package_dir.glob("*/migrations/[0-9][0-9][0-9][0-9]_*.sql"), key=lambda p: p.name)
    seen: dict[str, Path] = {}
    for path in files:
        number = path.name[:4]
        if number in seen:
            raise DuplicateMigrationNumber(f"마이그레이션 번호 {number}가 겹칩니다: {seen[number]} , {path}")
        seen[number] = path
    return files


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
