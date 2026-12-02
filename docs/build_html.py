"""docs/ 폴더의 마크다운 문서를 HTML 한 파일(docs/site/index.html)로 묶는다.

실행 (프로젝트 폴더에서):
    uv run --with markdown python docs/build_html.py

인터넷 없이 열린다. 문서 사이의 .md 링크와 절 링크(#제목)는 HTML 안 이동으로 바뀐다.
```mermaid 코드 블록은 그림으로 그린다. 그림 그리는 스크립트(mermaid.min.js)는 docs/site/에 함께 두며,
없으면 처음 한 번만 npm 공개 저장소에서 정해 둔 판을 내려받고 무결성 값을 확인한다.
"""

from __future__ import annotations

import base64
import hashlib
import html
import io
import posixpath
import re
import tarfile
import urllib.request
from pathlib import Path
from urllib.parse import unquote

import markdown
from markdown.extensions.toc import slugify_unicode

DOCS = Path(__file__).resolve().parent
OUT = DOCS / "site" / "index.html"

# 그림 스크립트. 판을 올릴 때는 세 값을 함께 바꾼다.
# MERMAID_INTEGRITY는 npm 저장소의 dist.integrity 값, MERMAID_JS_SHA256은 압축을 푼 mermaid.min.js의 SHA-256이다.
MERMAID_VERSION = "12.4.0"
MERMAID_INTEGRITY = "sha512-j2gvsGUFeS/53WdYLl9H5G2YtMZX9G/PlCvV3E5Pf4j5XSnK19DwazU6wki7OTcKeYKed7+qujRDLhy8NV2zBg=="
MERMAID_JS_SHA256 = "c0891e4c0413d0710ad193b431d8cbbe9d031636e51c467d11daa4721ba22094"
MERMAID_JS = OUT.parent / "mermaid.min.js"
MERMAID_LICENSE = OUT.parent / "mermaid-LICENSE.txt"

# (목차 묶음 이름, 문서 경로 목록). 경로는 docs/ 기준.
GROUPS: list[tuple[str, list[str]]] = [
    ("개요", ["README.md", "plan.md", "requirements.md", "status.md", "architecture.md", "flows.md", "screens.md", "database.md", "design-relationships.md", "privacy-policy-public-draft.md", "load-test.md", "operating-cost.md"]),
    ("학습", sorted(f"learning/{p.name}" for p in (DOCS / "learning").glob("*.md"))),
    ("기술 결정", ["decisions/README.md"]
     + sorted(f"decisions/{p.name}" for p in (DOCS / "decisions").glob("[0-9]*.md"))),
    ("조사", sorted(f"research/{p.name}" for p in (DOCS / "research").glob("*.md") if p.name != "remember.md")),
]

HREF_RE = re.compile(r'(?<![\w-])href="([^"]*)"')
IMG_SRC_RE = re.compile(r'(<img [^>]*?\bsrc=")([^"]*)(")')
MD_LINK_RE = re.compile(r"^([^#:]+\.md)(?:#(.*))?$")
ID_RE = re.compile(r'\sid="([^"]+)"')
MERMAID_RE = re.compile(r'<pre(?:\s[^>]*)?><code class="language-mermaid">(.*?)</code></pre>', re.S)


def doc_id(rel_path: str) -> str:
    return "doc-" + re.sub(r"[^a-zA-Z0-9]+", "-", rel_path.removesuffix(".md")).strip("-")


def title_of(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def to_html(text: str, did: str) -> str:
    # 제목마다 "문서번호--제목" 모양의 id를 붙인다. 한 페이지에 문서가 여럿이라 겹치지 않게 한다.
    def slug(value: str, sep: str) -> str:
        return f"{did}--{slugify_unicode(value, sep)}"

    body = markdown.markdown(
        text,
        extensions=["extra", "sane_lists", "toc"],
        extension_configs={"toc": {"slugify": slug}},
    )
    # mermaid 코드 블록은 그림 자리로 바꾼다. 글자는 이미 HTML 이스케이프돼 있어 그대로 둔다.
    return MERMAID_RE.sub(r'<pre class="mermaid">\1</pre>', body)


def ensure_mermaid() -> None:
    """그림 스크립트가 없거나 내용이 다르면 정해 둔 판을 내려받아 무결성 값을 확인한 뒤 둔다."""
    if (
        MERMAID_JS.exists()
        and MERMAID_LICENSE.exists()
        and hashlib.sha256(MERMAID_JS.read_bytes()).hexdigest() == MERMAID_JS_SHA256
    ):
        return
    url = f"https://registry.npmjs.org/mermaid/-/mermaid-{MERMAID_VERSION}.tgz"
    print(f"그림 스크립트 내려받기: {url}")
    data = urllib.request.urlopen(url, timeout=60).read()
    digest = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
    if digest != MERMAID_INTEGRITY:
        raise SystemExit("내려받은 파일의 무결성 값이 맞지 않습니다. 중단합니다.")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        try:
            js = tar.extractfile("package/dist/mermaid.min.js").read()  # type: ignore[union-attr]
            lic = tar.extractfile("package/LICENSE").read()  # type: ignore[union-attr]
        except (KeyError, AttributeError):
            raise SystemExit("압축 파일 안에서 mermaid.min.js나 LICENSE를 찾지 못했습니다.") from None
    if hashlib.sha256(js).hexdigest() != MERMAID_JS_SHA256:
        raise SystemExit("압축을 푼 mermaid.min.js의 SHA-256이 맞지 않습니다. 중단합니다.")
    MERMAID_JS.parent.mkdir(parents=True, exist_ok=True)
    MERMAID_LICENSE.write_bytes(lic)
    MERMAID_JS.write_bytes(js)


def rewrite_links(body: str, rel_path: str, ids: dict[str, set[str]]) -> str:
    """.md 링크와 절 링크(#제목)를 HTML 안 이동으로 바꾼다."""
    base = posixpath.dirname(rel_path)
    here = doc_id(rel_path)

    def repl(m: re.Match[str]) -> str:
        href = m.group(1)
        if href.startswith("#"):
            anchor = f"{here}--{unquote(href[1:])}"
            if anchor in ids[rel_path]:
                return f'href="#{anchor}" data-doc="{here}"'
            return m.group(0)
        md = MD_LINK_RE.match(href)
        if not md:
            # 문서가 아닌 파일(그림 등)로 가는 상대 경로는 docs/site/ 기준으로 한 단계 위를 가리키게 바꾼다
            if re.fullmatch(r"[^\s:/#][^\s:#]*\.[A-Za-z0-9]+", href):
                return f'href="../{posixpath.normpath(posixpath.join(base, href))}"'
            return m.group(0)
        target = posixpath.normpath(posixpath.join(base, md.group(1)))
        if target not in ids:
            # HTML에 넣지 않은 문서는 저장소의 원본 파일을 가리키게 한다
            return f'href="../{target}"' 
        tid = doc_id(target)
        anchor = f"{tid}--{unquote(md.group(2))}" if md.group(2) else ""
        dest = anchor if anchor in ids[target] else tid
        return f'href="#{dest}" data-doc="{tid}"'

    def img(m: re.Match[str]) -> str:
        # 그림은 문서 기준 경로로 적는다. 사이트는 docs/site/에 있으므로 한 단계 위를 가리키게 바꾼다.
        src = m.group(2)
        if ":" in src or src.startswith(("/", "#")):
            return m.group(0)
        return f"{m.group(1)}../{posixpath.normpath(posixpath.join(base, src))}{m.group(3)}"

    return IMG_SRC_RE.sub(img, HREF_RE.sub(repl, body))


def build() -> None:
    bodies: dict[str, str] = {}
    titles: dict[str, str] = {}
    for _, paths in GROUPS:
        for rel in paths:
            text = (DOCS / rel).read_text(encoding="utf-8")
            bodies[rel] = to_html(text, doc_id(rel))
            titles[rel] = title_of(text, rel)
    ids = {rel: set(ID_RE.findall(body)) for rel, body in bodies.items()}

    nav_parts: list[str] = []
    sections: list[str] = []
    first_id = ""
    for group, paths in GROUPS:
        items = []
        for rel in paths:
            did = doc_id(rel)
            first_id = first_id or did
            body = rewrite_links(bodies[rel], rel, ids)
            items.append(
                f'<li><a href="#{did}" data-doc="{did}">{html.escape(titles[rel])}</a></li>'
            )
            sections.append(
                f'<article id="{did}" class="doc" hidden>'
                f'<p class="path">docs/{html.escape(rel)}</p>{body}</article>'
            )
        nav_parts.append(f"<h2>{html.escape(group)}</h2><ul>{''.join(items)}</ul>")

    page = TEMPLATE.replace("{{NAV}}", "".join(nav_parts))
    page = page.replace("{{DOCS}}", "\n".join(sections))
    page = page.replace("{{FIRST}}", first_id)
    # 그림 스크립트를 먼저 갖춘다. 내려받기가 실패하면 HTML을 덮어쓰지 않고 멈춘다.
    if any('class="mermaid"' in b for b in bodies.values()):
        ensure_mermaid()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(f"생성: {OUT} (문서 {len(sections)}개)")


TEMPLATE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>인연노트 문서</title>
<style>
:root {
  --bg: #ffffff; --fg: #1f2328; --muted: #59636e; --line: #d1d9e0;
  --side: #f6f8fa; --code: #f3f4f6; --accent: #0969da; --active: #ddf4ff;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0d1117; --fg: #e6edf3; --muted: #9198a1; --line: #3d444d;
    --side: #151b23; --code: #1e242c; --accent: #4493f8; --active: #1f2d3d;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; display: flex; min-height: 100vh; background: var(--bg); color: var(--fg);
  font: 16px/1.7 "Pretendard", "Malgun Gothic", "Apple SD Gothic Neo", system-ui, sans-serif;
}
nav {
  width: 280px; flex-shrink: 0; background: var(--side); border-right: 1px solid var(--line);
  padding: 20px 14px; position: sticky; top: 0; height: 100vh; overflow-y: auto;
}
nav .brand { font-weight: 700; font-size: 18px; margin: 0 8px 12px; }
nav h2 {
  font-size: 12px; color: var(--muted); margin: 20px 8px 6px; letter-spacing: .04em;
}
nav ul { list-style: none; margin: 0; padding: 0; }
nav a {
  display: block; padding: 5px 8px; border-radius: 6px; color: var(--fg);
  text-decoration: none; font-size: 14px; line-height: 1.45;
}
nav a:hover { background: var(--active); }
nav a.active { background: var(--active); color: var(--accent); font-weight: 600; }
main { flex: 1; min-width: 0; padding: 32px 48px 80px; }
.doc { max-width: 860px; margin: 0 auto; }
.path { color: var(--muted); font-size: 13px; margin: 0 0 4px; }
h1 { font-size: 30px; margin: 0 0 20px; padding-bottom: 10px; border-bottom: 1px solid var(--line); }
h2 { font-size: 22px; margin: 36px 0 12px; padding-bottom: 6px; border-bottom: 1px solid var(--line); }
h3 { font-size: 18px; margin: 26px 0 8px; }
a { color: var(--accent); }
table { border-collapse: collapse; width: 100%; margin: 14px 0; font-size: 14.5px; display: block; overflow-x: auto; }
th, td { border: 1px solid var(--line); padding: 8px 12px; text-align: left; vertical-align: top; }
th { background: var(--side); }
tr:nth-child(even) td { background: color-mix(in srgb, var(--side) 50%, transparent); }
code { background: var(--code); padding: 2px 6px; border-radius: 4px; font-size: 90%;
  font-family: "D2Coding", Consolas, "SFMono-Regular", monospace; }
pre { background: var(--code); padding: 14px 16px; border-radius: 8px; overflow-x: auto;
  line-height: 1.5; border: 1px solid var(--line); }
pre code { background: none; padding: 0; font-size: 13.5px; }
blockquote { margin: 14px 0; padding: 4px 16px; border-left: 4px solid var(--line); color: var(--muted); }
li { margin: 3px 0; }
img { max-width: 100%; height: auto; }
pre.mermaid { background: none; border: none; text-align: center; padding: 8px 0; }
#menu { display: none; }
@media (max-width: 800px) {
  body { display: block; }
  nav { position: static; width: auto; height: auto; display: none; }
  nav.open { display: block; }
  #menu { display: block; margin: 12px; padding: 8px 14px; font-size: 15px;
    background: var(--side); color: var(--fg); border: 1px solid var(--line); border-radius: 6px; }
  main { padding: 16px 18px 60px; }
}
</style>
</head>
<body>
<button id="menu" type="button">목차 열기</button>
<nav id="nav"><div class="brand">인연노트 문서</div>{{NAV}}</nav>
<main>{{DOCS}}</main>
<script src="mermaid.min.js"></script>
<script>
(function () {
  var first = "{{FIRST}}";
  // 그림은 문서를 열 때 그린다. 숨겨진 문서에서 그리면 크기가 0으로 잡혀 그림이 깨진다.
  var hasMermaid = typeof mermaid !== "undefined";
  if (hasMermaid) {
    var dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: dark ? "dark" : "default" });
  }
  // 그리기는 한 번에 하나씩 차례로 한다. 그리는 사이 문서가 숨겨지면 원래 글로 되돌려 다음에 다시 그린다.
  var queue = Promise.resolve();
  function draw(article) {
    if (!hasMermaid) return;
    queue = queue.then(function () {
      if (article.hidden) return;
      var nodes = Array.prototype.slice.call(article.querySelectorAll("pre.mermaid:not([data-processed])"));
      if (!nodes.length) return;
      nodes.forEach(function (n) { if (n.dataset.src === undefined) n.dataset.src = n.textContent; });
      return mermaid.run({ nodes: nodes }).catch(function (e) { console.error(e); }).then(function () {
        if (!article.hidden) return;
        nodes.forEach(function (n) { n.removeAttribute("data-processed"); n.textContent = n.dataset.src; });
      });
    });
  }
  function show(id) {
    // id가 문서면 그 문서를, 문서 안의 제목이면 그 문서를 열고 제목으로 이동한다
    var el = id ? document.getElementById(id) : null;
    var target = el ? el.closest("article.doc") : null;
    if (!target) { target = document.getElementById(first); el = null; }
    document.querySelectorAll("article.doc").forEach(function (a) { a.hidden = a !== target; });
    draw(target);
    document.querySelectorAll("nav a").forEach(function (a) {
      a.classList.toggle("active", a.dataset.doc === target.id);
    });
    if (el && el !== target) { el.scrollIntoView(); } else { window.scrollTo(0, 0); }
    document.getElementById("nav").classList.remove("open");
  }
  // 주소의 한글은 %EB%AC... 모양으로 바뀌어 오므로 되돌린 뒤 찾는다
  function current() {
    try { return decodeURIComponent(location.hash.slice(1)); } catch (e) { return ""; }
  }
  window.addEventListener("hashchange", function () { show(current()); });
  document.getElementById("menu").addEventListener("click", function () {
    document.getElementById("nav").classList.toggle("open");
  });
  show(current());
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    build()
