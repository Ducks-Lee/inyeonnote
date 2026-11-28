"""마이그레이션 파일 모으기: 모든 모듈의 migrations/ 폴더를 번호 하나의 순서로 모은다."""

from pathlib import Path

import pytest

from namecard_server.shared.migrate import DuplicateMigrationNumber, migration_files


def _sql(root: Path, rel: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("SELECT 1;", encoding="utf-8")


def test_real_package_has_cards_migration():
    names = [p.name for p in migration_files()]
    # 실제 DB의 적용 기록과 같은 이름이어야 다시 적용하지 않는다
    assert names[:2] == ["0001_cards.sql", "0002_card_notes.sql"]


def test_files_from_all_modules_sorted_by_number(tmp_path: Path):
    _sql(tmp_path, "meetings/migrations/0002_meetings.sql")
    _sql(tmp_path, "cards/migrations/0001_cards.sql")
    _sql(tmp_path, "cards/migrations/0003_card_photos.sql")
    _sql(tmp_path, "cards/migrations/notes.sql")  # 번호 없는 파일은 무시
    assert [p.name for p in migration_files(tmp_path)] == ["0001_cards.sql", "0002_meetings.sql", "0003_card_photos.sql"]


def test_duplicate_number_across_modules_stops(tmp_path: Path):
    _sql(tmp_path, "cards/migrations/0002_a.sql")
    _sql(tmp_path, "meetings/migrations/0002_b.sql")
    with pytest.raises(DuplicateMigrationNumber):
        migration_files(tmp_path)
