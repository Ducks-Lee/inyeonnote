"""그림 초안(mermaid 글)을 미리보기 SVG로 그린다. 문서에 실리는 그림은 만들지 않는다.

실행 (프로젝트 폴더에서):
    uv run --with markdown python docs/render_diagrams.py                 # 초안 전부
    uv run --with markdown python docs/render_diagrams.py flows/03-03     # 하나만
    uv run --with markdown python docs/render_diagrams.py --out <폴더>    # 결과 폴더 지정

- 초안: docs/diagrams/ 바로 아래 폴더의 *.mmd (파일 하나에 그림 하나). 예: flows(흐름도), overview(구조·상태 그림)
- 결과: 임시 폴더(기본은 시스템 임시 폴더의 namecard-diagram-preview)의 <같은 폴더>/<같은 이름>.svg.
  그림의 흐름과 글을 먼저 맞춰 보는 용도다.
- 문서에 실리는 그림(docs/images/)은 docs/diagrams/draw/build.py가 그린다. 이 스크립트는 docs/images/를 건드리지 않는다.

그리는 방법: 문서 사이트와 같은 mermaid.min.js(docs/site/, 판은 build_html.py에 정해 둠)를 이 PC의 Chrome에서 돌린다.
Chrome을 화면 없이 원격 조종 모드(DevTools 프로토콜)로 띄우고, 표준 라이브러리만으로 붙어 그림을 받아 온다.
(Chrome 158부터 --dump-dom이 빈 결과를 내서 이 방식을 쓴다.) 글자는 SVG 글자(text)로 그려 어느 뷰어에서도 보인다.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from build_html import MERMAID_JS, ensure_mermaid

DOCS = Path(__file__).resolve().parent
DIAGRAMS = DOCS / "diagrams"  # 아래 폴더마다 미리보기 폴더의 <같은 폴더>로 만든다
DEFAULT_OUT = Path(tempfile.gettempdir()) / "namecard-diagram-preview"
# 임시 페이지는 mermaid.min.js 옆에 실행마다 다른 이름(_render_diagrams_<프로세스 번호>.html)으로 잠깐 두고 지운다.
# 두 번 동시에 돌려도 서로의 페이지를 지우지 않는다
PAGE = MERMAID_JS.parent / f"_render_diagrams_{os.getpid()}.html"

FONT = "'Malgun Gothic','Apple SD Gothic Neo','Noto Sans KR',sans-serif"
CONFIG = {
    "startOnLoad": False,
    "theme": "default",
    "securityLevel": "strict",
    "fontFamily": FONT,
    "themeVariables": {"fontFamily": FONT},
    "htmlLabels": False,  # mermaid 11부터 이 자리. 아래 flowchart 안 값은 예전 판용
    "flowchart": {"htmlLabels": False, "wrappingWidth": 400},
}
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


class DevTools:
    """Chrome 원격 조종(DevTools 프로토콜)에 웹소켓으로 붙는 최소한의 클라이언트. 이 스크립트에 필요한 만큼만 만든다."""

    def __init__(self, ws_url: str):
        u = urlparse(ws_url)
        self._sock = socket.create_connection((u.hostname, u.port), timeout=120)
        key = base64.b64encode(os.urandom(16)).decode()
        self._sock.sendall(
            f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        head = b""
        while b"\r\n\r\n" not in head:
            byte = self._sock.recv(1)
            if not byte:  # 연결 단계에서 Chrome이 끊었다(빈 값이 계속 와서 끝없이 돌지 않게 멈춘다)
                raise SystemExit("Chrome 원격 조종 연결이 끊겼습니다")
            head += byte
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise SystemExit(f"Chrome 원격 조종에 붙지 못했습니다: {head[:80]!r}")
        self._next_id = 0

    def _read(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = self._sock.recv(n - len(data))
            if not chunk:
                raise SystemExit("Chrome 원격 조종 연결이 끊겼습니다")
            data += chunk
        return data

    def _send(self, text: str) -> None:
        payload = text.encode()
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            header = struct.pack("!BB", 0x81, 0x80 | n)
        elif n < 65536:
            header = struct.pack("!BBH", 0x81, 0x80 | 126, n)
        else:
            header = struct.pack("!BBQ", 0x81, 0x80 | 127, n)
        self._sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _recv(self) -> str:
        parts: list[bytes] = []
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            data = self._read(n)
            if b1 & 0x0F in (0x1, 0x0):
                parts.append(data)
                if b1 & 0x80:
                    return b"".join(parts).decode()

    def call(self, method: str, **params: object) -> dict:
        self._next_id += 1
        self._send(json.dumps({"id": self._next_id, "method": method, "params": params}))
        while True:
            message = json.loads(self._recv())
            if message.get("id") == self._next_id:
                if "error" in message:
                    raise SystemExit(f"Chrome 원격 조종 오류({method}): {message['error']}")
                return message["result"]

    def evaluate(self, expression: str) -> object:
        result = self.call("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in result:
            raise SystemExit(f"페이지 안 오류: {result['exceptionDetails'].get('text')}")
        return result["result"].get("value")

    def close(self) -> None:
        self._sock.close()


def render_all(sources: dict[str, str]) -> dict[str, dict]:
    profile = tempfile.mkdtemp(prefix="namecard-render-")  # 떠 있는 Chrome과 섞이지 않게 임시 프로필을 쓴다
    chrome = subprocess.Popen(
        [find_chrome(), "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
         "--allow-file-access-from-files", f"--user-data-dir={profile}", "--remote-debugging-port=0", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        port_file = Path(profile) / "DevToolsActivePort"
        for _ in range(100):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.2)
        else:
            raise SystemExit("Chrome 원격 조종 모드가 뜨지 않았습니다")
        port = port_file.read_text().split()[0]
        targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10).read())
        page = next((t for t in targets if t.get("type") == "page"), None)
        if page is None:
            raise SystemExit("Chrome에 열린 페이지가 없습니다")
        tools = DevTools(page["webSocketDebuggerUrl"])
        try:
            tools.call("Page.navigate", url=PAGE.as_uri())
            for _ in range(100):
                if tools.evaluate("typeof mermaid") == "object":
                    break
                time.sleep(0.2)
            else:
                raise SystemExit("페이지에서 mermaid를 불러오지 못했습니다")
            script = f"""(async () => {{
  mermaid.initialize({json.dumps(CONFIG)});
  const sources = {json.dumps(sources, ensure_ascii=False)};
  const out = {{}};
  let i = 0;
  for (const [name, code] of Object.entries(sources)) {{
    try {{ out[name] = {{ ok: true, text: (await mermaid.render("d" + (i++), code)).svg }}; }}
    catch (e) {{ out[name] = {{ ok: false, text: String((e && e.message) || e) }}; }}
  }}
  return JSON.stringify(out);
}})()"""
            return json.loads(tools.evaluate(script))
        finally:
            tools.close()
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=10)
        except subprocess.TimeoutExpired:
            chrome.kill()
        shutil.rmtree(profile, ignore_errors=True)


def finish_svg(svg: str) -> str:
    # 문서 폭에 맞춰 늘어나지 않게 그림 원래 크기를 적는다. 어두운 화면의 뷰어에서도 읽히게 흰 바탕을 깐다
    m = re.search(r'viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)"', svg)
    if m:
        w, h = (round(float(v)) for v in m.groups())
        svg = svg.replace('width="100%"', f'width="{w}" height="{h}"', 1)
    svg = svg.replace('style="', 'style="background-color: white; ', 1)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + svg + "\n"


def main(argv: list[str]) -> None:
    out_root = DEFAULT_OUT
    if "--out" in argv:
        i = argv.index("--out")
        if i + 1 >= len(argv):
            raise SystemExit("--out 뒤에 미리보기를 둘 폴더를 적어 주세요")
        out_root = Path(argv[i + 1]).resolve()
        argv = argv[:i] + argv[i + 2 :]
    repo = DOCS.parent.resolve()
    if out_root == repo or repo in out_root.parents:
        raise SystemExit("미리보기는 저장소 밖에 씁니다. 문서 그림(docs/images/)은 docs/diagrams/draw/build.py로 만듭니다")
    # .mmd가 하나라도 있는 바로 아래 폴더만 다룬다
    folders = sorted(p for p in DIAGRAMS.iterdir() if p.is_dir() and any(p.glob("*.mmd")))
    sources = {(f.name, p.stem): p.read_text(encoding="utf-8") for f in folders for p in sorted(f.glob("*.mmd"))}
    if argv:  # 고른 초안만 (예: flows/03-03)
        wanted = {tuple(a.replace("\\", "/").removesuffix(".mmd").split("/", 1)) for a in argv}
        unknown = wanted - set(sources)
        if unknown:
            raise SystemExit("초안이 없습니다: " + ", ".join("/".join(k) for k in sorted(unknown)))
        sources = {k: v for k, v in sources.items() if k in wanted}
    if not sources:
        raise SystemExit(f"그림 초안이 없습니다: {DIAGRAMS}")
    ensure_mermaid()
    PAGE.write_text(f'<!doctype html><meta charset="utf-8"><script src="{MERMAID_JS.name}"></script>', encoding="utf-8")
    keys = {f"{folder}/{name}": (folder, name) for folder, name in sources}  # 결과 이름: 폴더/그림
    try:
        found = render_all({k: sources[v] for k, v in keys.items()})
    finally:
        PAGE.unlink(missing_ok=True)
    failed = {name: r["text"] for name, r in found.items() if not r["ok"]}
    missing = [name for name in keys if name not in found]
    if failed or missing:
        for name in missing:
            print(f"그리지 못함(결과 없음): {name}", file=sys.stderr)
        for name, text in failed.items():
            print(f"그리지 못함: {name}: {text}", file=sys.stderr)
        raise SystemExit(1)
    for key, (folder, name) in keys.items():
        out = out_root / folder
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{name}.svg").write_text(finish_svg(found[key]["text"]), encoding="utf-8")
    print(f"미리보기 {len(keys)}개: {out_root}")


if __name__ == "__main__":
    main(sys.argv[1:])
