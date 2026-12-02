"""문서 그림(SVG)을 다시 만든다.

    uv run --with pillow python docs/diagrams/draw/build.py            # 전부
    uv run --with pillow python docs/diagrams/draw/build.py flows/03-03  # 하나만
    uv run --with pillow python docs/diagrams/draw/build.py --png <폴더>  # PNG로도 찍어 확인

결과는 docs/images/<폴더>/<이름>.svg 에 쓴다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import flowcharts  # noqa: E402
import others  # noqa: E402
import sequences  # noqa: E402
from kit import Diagram  # noqa: E402

IMAGES = HERE.parent.parent / "images"
# 그리기 코드 없이 SVG를 직접 고치는 그림. --png로 전부 찍을 때 함께 찍는다
HAND_DRAWN = ["architecture", "user-journey", "flows/05-03", "overview/exchange-states", "requirements/01-system-scope"]

# docs/render_diagrams.py와 같은 순서로 찾는다
CHROME_CANDIDATES = [
    os.environ.get("CHROME_PATH", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
]


def find_chrome() -> str:
    for path in CHROME_CANDIDATES:
        if path and Path(path).exists():
            return path
    raise SystemExit("Chrome을 찾지 못했습니다. CHROME_PATH 환경 변수에 chrome 실행 파일 경로를 넣어 주세요.")


def registry() -> dict:
    out = {}
    for mod in (sequences, flowcharts, others):
        out.update(mod.ALL)
    return out


def build(name: str, fn) -> Path:
    d = fn()
    if not isinstance(d, Diagram):  # Sequence, Flow
        d = d.render()
    path = IMAGES / f"{name}.svg"
    d.save(path)
    return path


def screenshot(svg: Path, png_dir: Path) -> Path:
    import re

    head = svg.read_text(encoding="utf-8")[:400]
    w, h = re.search(r'width="(\d+)" height="(\d+)"', head).groups()
    prefix = "" if svg.parent == IMAGES else svg.parent.name + "-"
    png = png_dir / (prefix + svg.stem + ".png")
    subprocess.run(
        [
            find_chrome(),
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            f"--window-size={w},{h}",
            f"--screenshot={png}",
            svg.as_uri(),
        ],
        check=True,
        capture_output=True,
    )
    return png


def main(argv: list[str]) -> None:
    png_dir = None
    if "--png" in argv:
        i = argv.index("--png")
        if i + 1 >= len(argv):
            raise SystemExit("--png 뒤에 PNG를 둘 폴더를 적어 주세요")
        png_dir = Path(argv[i + 1])
        png_dir.mkdir(parents=True, exist_ok=True)
        argv = argv[:i] + argv[i + 2 :]
    reg = registry()
    names = [a.replace("\\", "/").removesuffix(".svg") for a in argv] or list(reg)
    for name in names:
        if name not in reg:
            hint = " (손그림이라 SVG를 직접 고칩니다)" if name in HAND_DRAWN else ""
            raise SystemExit(f"그리기 코드가 없는 그림입니다: {name}{hint}")
    for name in names:
        path = build(name, reg[name])
        line = f"{name}.svg"
        if png_dir:
            line += f" → {screenshot(path, png_dir).name}"
        print(line)
    if png_dir and not argv:
        for name in HAND_DRAWN:
            print(f"{name}.svg (손그림) → {screenshot(IMAGES / f'{name}.svg', png_dir).name}")


if __name__ == "__main__":
    main(sys.argv[1:])
