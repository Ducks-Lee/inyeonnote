"""구조 규칙 검사: 모듈 경계와 모듈 안 계층 의존 방향.

구조(docs/decisions/008-code-structure.md):
- 기능 모듈(cards 등): 패키지 맨 위의 폴더. 안에 api, application, domain, infra 계층을 둔다.
- shared: 여러 모듈이 함께 쓰는 것. 기능 모듈을 import하지 않는다.
- main.py: 조립. 검사에서 뺀다.

규칙:
1. 모듈 안 계층: api → application → domain, infra → domain. domain은 자기 자신만 쓴다.
2. 다른 기능 모듈은 그 모듈의 공개 창구(패키지 맨 위, 예: namecard_server.cards)만 쓸 수 있고,
   가져오는 이름은 공개 창구의 공개 목록(__all__)에 있어야 한다.
3. shared는 기능 모듈과 main을 쓰지 않는다.

import 문(절대·상대 경로 모두)을 읽어 검사한다. importlib처럼 실행 중에 불러오는 것은 잡지 못한다.
"""

import ast
from dataclasses import dataclass
from pathlib import Path

PACKAGE = "namecard_server"
ROOT = Path(__file__).resolve().parents[1] / "src" / PACKAGE

SHARED = "shared"
MODULE_ROOT = "__init__"  # 모듈의 공개 창구 파일
LAYERS = {"api", "application", "domain", "infra"}

# 모듈 안에서 계층별로 쓸 수 있는 같은 모듈의 계층. 공개 창구는 모듈 안 어느 계층이든 쓸 수 있다.
ALLOWED_LAYERS = {
    "domain": {"domain"},
    "application": {"application", "domain"},
    "api": {"api", "application", "domain"},
    "infra": {"infra", "domain"},
    MODULE_ROOT: LAYERS,
}
# shared와 패키지 맨 위(__version__)를 쓸 수 있는 계층
MAY_USE_SHARED = {"api", "infra", MODULE_ROOT}
# 다른 기능 모듈의 공개 창구를 쓸 수 있는 계층. 도메인은 다른 모듈을 모른다.
MAY_USE_OTHER_MODULES = {"application", "api", "infra", MODULE_ROOT}


@dataclass(frozen=True)
class Target:
    kind: str  # "root", "main", "shared", "module"
    module: str = ""  # kind == "module"일 때 모듈 이름
    layer: str = ""  # 모듈 안 계층 이름. 공개 창구(패키지 맨 위)를 가리키면 ""
    name: str = ""  # 공개 창구에서 이름을 가져올 때 그 이름 (from namecard_server.cards import X 의 X)


def _feature_modules(root: Path) -> set[str]:
    return {p.name for p in root.iterdir() if p.is_dir() and p.name not in {SHARED, "__pycache__"}}


def _exists(root: Path, dotted: str) -> bool:
    """'namecard_server.cards.api' 같은 이름이 실제 파일이나 폴더인지."""
    rel = Path(*dotted.split(".")[1:])
    return (root / rel).is_dir() or (root / rel).with_suffix(".py").is_file()


def _exports(root: Path, module: str) -> set[str]:
    """모듈 공개 창구(__init__.py)의 __all__에 적힌 이름들. 없으면 빈 집합."""
    init = root / module / "__init__.py"
    if not init.is_file():
        return set()
    for node in ast.walk(ast.parse(init.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            return {e.value for e in getattr(node.value, "elts", []) if isinstance(e, ast.Constant)}
    return set()


def _classify(dotted: str, modules: set[str], name: str = "") -> Target | None:
    parts = dotted.split(".")
    if parts[0] != PACKAGE:
        return None
    if len(parts) == 1:
        return Target("root")
    head = parts[1]
    if head == "main":
        return Target("main")
    if head == SHARED:
        return Target("shared")
    if head in modules:
        layer = parts[2] if len(parts) > 2 else ""
        return Target("module", head, MODULE_ROOT if layer == MODULE_ROOT else layer, name if not layer else "")
    return Target("root")


def imported_targets(path: Path, root: Path) -> set[Target]:
    modules = _feature_modules(root)
    # 이 파일이 속한 패키지 이름. 예: cards/api.py → namecard_server.cards
    package_parts = [PACKAGE, *path.relative_to(root).parent.parts]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[tuple[str, str]] = set()  # (가리키는 모듈 이름, 그 모듈에서 가져온 이름)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update((alias.name, "") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:  # 상대 경로 import는 실제 이름으로 바꾼다
                base = package_parts[: len(package_parts) - (node.level - 1)]
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            for alias in node.names:
                # from namecard_server.cards import api 처럼 가져오는 것이 하위 파일이면 그 파일을 가리킨다
                candidate = f"{module}.{alias.name}"
                names.add((candidate, "") if _exists(root, candidate) else (module, alias.name))
    return {t for dotted, name in names if (t := _classify(dotted, modules, name)) is not None}


def _check_shared(rel: str, targets: set[Target]) -> list[str]:
    return [f"{rel} → {t.kind}{':' + t.module if t.module else ''}: shared는 기능 모듈과 main을 쓰지 않는다"
            for t in targets if t.kind in {"module", "main"}]


def _check_module(rel: str, module: str, layer: str, targets: set[Target], root: Path) -> list[str]:
    if layer not in ALLOWED_LAYERS:
        return [f"{rel}: 모듈 안 파일 이름은 {sorted(LAYERS)} 중 하나여야 한다"]
    found = []
    for t in sorted(targets, key=lambda t: (t.kind, t.module, t.layer)):
        if t.kind == "main":
            found.append(f"{rel} → main: main은 조립 전용이다")
        elif t.kind in {"shared", "root"} and layer not in MAY_USE_SHARED:
            found.append(f"{rel} → {t.kind}: {layer} 계층은 {t.kind}를 쓰지 않는다")
        elif t.kind == "module" and t.module == module:
            if t.layer == "" or t.layer not in ALLOWED_LAYERS[layer]:
                found.append(f"{rel} → {module}.{t.layer or '(공개 창구)'}: 모듈 안 계층 방향 위반")
        elif t.kind == "module":
            if layer not in MAY_USE_OTHER_MODULES:
                found.append(f"{rel} → {t.module}: {layer} 계층은 다른 모듈을 쓰지 않는다")
            elif t.layer != "":
                found.append(f"{rel} → {t.module}.{t.layer}: 다른 모듈은 공개 창구만 쓴다")
            elif t.name and t.name not in _exports(root, t.module):
                found.append(f"{rel} → {t.module}.{t.name}: 공개 목록(__all__)에 없는 이름이다")
    return found


def violations(root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel_path = path.relative_to(root)
        if len(rel_path.parts) == 1:  # 패키지 맨 위의 main.py, __init__.py
            continue
        rel = rel_path.as_posix()
        targets = imported_targets(path, root)
        unit = rel_path.parts[0]
        if unit == "__pycache__":
            continue
        if unit == SHARED:
            found += _check_shared(rel, targets)
        else:
            layer = Path(rel_path.parts[1]).stem
            found += _check_module(rel, unit, layer, targets, root)
    return found


def test_structure_rules():
    assert violations(ROOT) == []


def _write(root: Path, rel: str, source: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def _fake_package(tmp_path: Path) -> Path:
    for rel in [
        "__init__.py", "main.py",
        "shared/__init__.py", "shared/config.py", "shared/db.py",
        "cards/__init__.py", "cards/api.py", "cards/application.py", "cards/domain.py",
        "cards/infra/__init__.py", "cards/infra/repo.py",
        "meetings/__init__.py", "meetings/application.py", "meetings/domain.py",
    ]:
        _write(tmp_path, rel)
    return tmp_path


def test_allowed_imports_pass(tmp_path: Path):
    root = _fake_package(tmp_path)
    _write(root, "cards/domain.py", "from . import domain\nfrom namecard_server.cards.domain import Card\n")
    _write(root, "cards/application.py", "from .domain import Card\n")
    _write(root, "cards/api.py", "from namecard_server import __version__\nfrom namecard_server.shared.config import S\n"
                                 "from ..cards.application import CardService\n")
    _write(root, "cards/infra/repo.py", "from namecard_server.cards.domain import Card\nfrom ...shared.db import Db\n")
    _write(root, "cards/__init__.py", "from namecard_server.cards.api import router\nfrom .infra.repo import Repo\n"
                                      "__all__ = ['CardService', 'router']\n")
    _write(root, "meetings/application.py", "from namecard_server.cards import CardService\n"
                                            "from namecard_server import cards\n")
    _write(root, "shared/db.py", "from namecard_server.shared.config import S\nfrom namecard_server import __version__\n")
    _write(root, "main.py", "from namecard_server.cards.infra.repo import Repo\n")  # main은 검사하지 않는다
    assert violations(root) == []


def test_checker_catches_violations(tmp_path: Path):
    root = _fake_package(tmp_path)
    _write(root, "cards/__init__.py", "from .infra.repo import Repo\n__all__ = ['CardService']\n")
    cases = {
        # 모듈 안 계층 방향
        "cards/domain.py": "from namecard_server.cards.infra.repo import Repo\n",
        "cards/application.py": "from ..cards.api import router\n",
        "cards/infra/repo.py": "from namecard_server.cards.api import router\n",
        "cards/api.py": "from namecard_server.cards import infra\n",
        # 도메인은 shared도, 다른 모듈도 쓰지 않는다
        "meetings/domain.py": "from namecard_server.shared.config import S\nfrom namecard_server import cards\n",
        # 다른 모듈의 내부 파일 직접 사용
        "meetings/application.py": "from namecard_server.cards.domain import Card\n",
        # 공개 창구 안으로 가져왔지만 공개 목록(__all__)에는 없는 이름
        "meetings/api.py": "from namecard_server.cards import Repo\n",
        # shared → 기능 모듈, main
        "shared/db.py": "from namecard_server.cards import CardService\n",
        "shared/config.py": "import namecard_server.main\n",
        # 계층 이름이 아닌 파일
        "meetings/helpers.py": "",
    }
    for rel, source in cases.items():
        _write(root, rel, source)

    flagged = {v.split(" ")[0].rstrip(":") for v in violations(root)}
    assert flagged == set(cases)
    found = violations(root)
    assert any("meetings/application.py → cards.domain: 다른 모듈은 공개 창구만 쓴다" == v for v in found)
    assert sum(v.startswith("meetings/domain.py") for v in found) == 2
    assert "meetings/api.py → cards.Repo: 공개 목록(__all__)에 없는 이름이다" in found
