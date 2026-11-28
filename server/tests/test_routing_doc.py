"""라우팅 문서(docs/README.md)가 서버의 모든 모듈을 안내하는지 검사한다.

새 모듈 폴더를 만들고 문서에 "서버 `<모듈>/`" 안내를 넣지 않으면 실패한다.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "server" / "src" / "namecard_server"
ROUTING_DOC = ROOT / "docs" / "README.md"


def server_modules(package: Path) -> list[str]:
    """패키지 바로 아래의 모듈 폴더(__init__.py가 있는 폴더) 이름."""
    return sorted(p.name for p in package.iterdir() if p.is_dir() and (p / "__init__.py").exists())


def missing_modules(package: Path, doc_text: str) -> list[str]:
    return [m for m in server_modules(package) if f"서버 `{m}/`" not in doc_text]


def test_routing_doc_lists_every_server_module():
    assert missing_modules(PACKAGE, ROUTING_DOC.read_text(encoding="utf-8")) == []


def test_checker_finds_missing_module(tmp_path: Path):
    for name in ("cards", "billing"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()  # __init__.py가 없는 폴더는 모듈이 아니다
    assert missing_modules(tmp_path, "① 서버 `cards/` (공개 창구)") == ["billing"]
