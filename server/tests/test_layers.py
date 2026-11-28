"""계층 의존 방향 검사.

규칙: api → application → domain, infra → domain. domain은 자기 자신만 쓴다.
import 문(절대·상대 경로 모두)을 읽어 검사한다. importlib처럼 실행 중에 불러오는 것은 잡지 못한다.
"""

import ast
from pathlib import Path

PACKAGE = "namecard_server"
ROOT = Path(__file__).resolve().parents[1] / "src" / PACKAGE

# 계층별로 불러와도 되는 대상. "config"는 설정 파일, "root"는 패키지 맨 위(__version__ 등)
ALLOWED = {
    "domain": {"domain"},
    "application": {"application", "domain"},
    "api": {"api", "application", "domain", "config", "root"},
    "infra": {"infra", "domain", "config", "root"},
}


def _module_names(root: Path) -> set[str]:
    """패키지 맨 위에 있는 하위 패키지와 모듈 이름."""
    return {p.stem for p in root.iterdir() if p.suffix == ".py" or p.is_dir()} - {"__init__"}


def _layer_of(dotted: str, modules: set[str]) -> str | None:
    """'namecard_server.infra.db' 같은 이름이 어느 계층인지. 이 패키지 밖이면 None."""
    parts = dotted.split(".")
    if parts[0] != PACKAGE:
        return None
    if len(parts) == 1:
        return "root"
    return parts[1] if parts[1] in modules else "root"


def imported_layers(path: Path, root: Path) -> set[str]:
    modules = _module_names(root)
    # 이 파일이 속한 패키지 이름. 예: domain/rules.py → namecard_server.domain
    package_parts = [PACKAGE, *path.relative_to(root).parent.parts]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    layers: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if (layer := _layer_of(alias.name, modules)) is not None:
                    layers.add(layer)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:  # 상대 경로 import는 실제 이름으로 바꾼다
                base = package_parts[: len(package_parts) - (node.level - 1)]
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            if module == PACKAGE:  # from namecard_server import infra → 가져오는 이름이 계층
                for alias in node.names:
                    layers.add(alias.name if alias.name in modules else "root")
            elif (layer := _layer_of(module, modules)) is not None:
                layers.add(layer)
    return layers


def violations(root: Path) -> list[str]:
    found = []
    for layer, allowed in ALLOWED.items():
        if not (root / layer).is_dir():
            continue
        for path in sorted((root / layer).rglob("*.py")):
            bad = imported_layers(path, root) - allowed
            if bad:
                found.append(f"{path.relative_to(root).as_posix()} → {sorted(bad)}")
    return found


def test_layer_dependencies():
    assert violations(ROOT) == []


def _write(root: Path, rel: str, source: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def _fake_package(tmp_path: Path) -> Path:
    for name in ("domain", "application", "api", "infra"):
        _write(tmp_path, f"{name}/__init__.py", "")
    _write(tmp_path, "config.py", "")
    _write(tmp_path, "main.py", "")
    return tmp_path


def test_allowed_imports_pass(tmp_path: Path):
    root = _fake_package(tmp_path)
    _write(root, "domain/quota.py", "from . import other\nfrom namecard_server.domain.x import y\n")
    _write(root, "application/use.py", "from ..domain.quota import can_use\n")
    _write(root, "api/route.py", "from namecard_server import __version__\nfrom namecard_server.config import S\n")
    _write(root, "infra/db.py", "from namecard_server.domain.quota import Port\n")
    assert violations(root) == []


def test_checker_catches_violations(tmp_path: Path):
    root = _fake_package(tmp_path)
    cases = {
        "domain/a.py": ("from namecard_server.infra.db import x\n", ["infra"]),
        "domain/b.py": ("from ..infra.db import x\n", ["infra"]),
        "domain/c.py": ("from namecard_server import infra\n", ["infra"]),
        "domain/d.py": ("from namecard_server.config import Settings\n", ["config"]),
        "domain/e.py": ("import namecard_server.main\n", ["main"]),
        "application/f.py": ("from namecard_server.api.health import router\n", ["api"]),
        "infra/g.py": ("from namecard_server.api.health import router\n", ["api"]),
        "api/h.py": ("from namecard_server.infra.db import repo\n", ["infra"]),
    }
    for rel, (source, _) in cases.items():
        _write(root, rel, source)

    expected = sorted(f"{rel} → {layers}" for rel, (_, layers) in cases.items())
    assert sorted(violations(root)) == expected
