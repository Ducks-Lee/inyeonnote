"""문서 그림을 SVG로 그리는 공용 부품.

상자, 판단 마름모, 화살표, 가로 칸, 번호 동그라미, 범례, 주고받는 순서 그림(시퀀스)을 그린다.
글자 폭은 실제 글꼴(맑은 고딕)로 재서 상자 폭을 글자에 맞춘다. 글꼴 파일이 없으면 어림값을 쓴다.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from pathlib import Path

FONT_FAMILY = "'Malgun Gothic','Apple SD Gothic Neo','Noto Sans KR',sans-serif"
TEXT = "#1F2937"
SUB = "#475569"

# 상자 종류: (채움, 테두리, 테두리 굵기)
KINDS = {
    "user": ("#FFFFFF", "#64748B", 1.2),  # 사용자 행동
    "screen": ("#FFFFFF", "#3B82F6", 1.2),  # 화면 반응
    "main": ("#DBEAFE", "#2563EB", 1.8),  # 기본 경로에서 중요한 단계
    "goal": ("#DCFCE7", "#16A34A", 1.8),  # 끝나는 곳, 목표
    "alt": ("#F1F5F9", "#94A3B8", 1.2),  # 다른 길, 실패 안내
    "warn": ("#FFEDD5", "#EA580C", 1.6),  # 주의, 만료
    "server": ("#FFFFFF", "#A16207", 1.2),  # 서버 처리
    "teal": ("#FFFFFF", "#0D9488", 1.2),
    "purple": ("#FFFFFF", "#7C3AED", 1.2),
    "note": ("#F8FAFC", "#94A3B8", 1.0),
}
DECISION = ("#FEF3C7", "#D97706", 1.4)

# 선 색 이름 → 색
COLORS = {
    "gray": "#475569",
    "blue": "#2563EB",
    "green": "#16A34A",
    "orange": "#EA580C",
    "teal": "#0D9488",
    "purple": "#7C3AED",
    "slate": "#64748B",
    "brown": "#A16207",
}

_fonts: dict = {}


def _font(size: float, bold: bool):
    key = (size, bold)
    if key not in _fonts:
        try:
            from PIL import ImageFont

            name = "malgunbd.ttf" if bold else "malgun.ttf"
            _fonts[key] = ImageFont.truetype(f"C:/Windows/Fonts/{name}", round(size * 4))
        except Exception:  # 글꼴이나 Pillow가 없으면 어림값
            _fonts[key] = None
    return _fonts[key]


def text_width(text: str, size: float = 13, bold: bool = False) -> float:
    f = _font(size, bold)
    if f is not None:
        return f.getlength(text) / 4
    w = 0.0
    for ch in text:
        w += size * (1.0 if ord(ch) > 0x2E80 else 0.58 if ch != " " else 0.3)
    return w * (1.05 if bold else 1)


def wrap(text: str, max_w: float, size: float = 13, bold: bool = False) -> list[str]:
    """띄어쓰기 단위로 줄을 나눈다. 한 단어가 너무 길면 글자 단위로 자른다."""
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = word if not cur else cur + " " + word
            if text_width(cand, size, bold) <= max_w:
                cur = cand
                continue
            if cur:
                lines.append(cur)
            cur = word
            while text_width(cur, size, bold) > max_w and len(cur) > 1:
                i = len(cur)
                while i > 1 and text_width(cur[:i], size, bold) > max_w:
                    i -= 1
                lines.append(cur[:i])
                cur = cur[i:]
        lines.append(cur)
    return lines


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self):
        return self.x + self.w / 2

    @property
    def cy(self):
        return self.y + self.h / 2

    @property
    def r(self):
        return self.x + self.w

    @property
    def b(self):
        return self.y + self.h

    def top(self, dx=0):
        return (self.cx + dx, self.y)

    def bottom(self, dx=0):
        return (self.cx + dx, self.b)

    def left(self, dy=0):
        return (self.x, self.cy + dy)

    def right(self, dy=0):
        return (self.r, self.cy + dy)


class Diagram:
    def __init__(self, title: str, width: float = 0, height: float = 0):
        self.title = title
        self.width = width
        self.height = height
        self.back: list[str] = []  # 칸, 묶음 영역
        self.lines: list[str] = []  # 선
        self.front: list[str] = []  # 상자, 글자
        self.markers: set[str] = set()
        self.max_x = 0.0
        self.max_y = 0.0

    # ---------- 크기 기록 ----------
    def _grow(self, x, y):
        self.max_x = max(self.max_x, x)
        self.max_y = max(self.max_y, y)

    # ---------- 글자 ----------
    def text(self, x, y, s, size=13, color=TEXT, anchor="middle", bold=False, layer="front"):
        attrs = f'x="{x:.1f}" y="{y:.1f}"'
        if anchor != "start":
            attrs += f' text-anchor="{anchor}"'
        if size != 13:
            attrs += f' font-size="{size}"'
        if color != TEXT:
            attrs += f' fill="{color}"'
        if bold:
            attrs += ' font-weight="700"'
        getattr(self, layer).append(f"<text {attrs}>{escape(s)}</text>")
        w = text_width(s, size, bold)
        right = x + (w if anchor == "start" else w / 2 if anchor == "middle" else 0)
        self._grow(right, y + 4)

    # ---------- 상자 ----------
    def box(self, cx, cy, lines, kind="user", w=None, h=None, title_bold=None, pad=18, min_w=96, x=None, y=None, rx=8, bold_main=None):
        """lines: 첫 줄은 13px 본문, 나머지는 11.5px 회색 보조.
        "**글**"처럼 쓰면 본문 크기 줄(본문이 여러 줄일 때). 굵기는 bold_main을 따른다(기본: 굵게)."""
        if isinstance(lines, str):
            lines = [lines]
        fill, stroke, sw = KINDS[kind]
        bold0 = title_bold if title_bold is not None else kind in ("main", "goal")
        star_bold = True if bold_main is None else bold_main
        specs = []
        for i, s in enumerate(lines):
            star = s.startswith("**")
            s = s.strip("*")
            size, color = (13, TEXT) if i == 0 else (11.5, SUB)
            if star:
                size, color = 13, TEXT
            specs.append((s, size, color, (star and star_bold) or (i == 0 and bold0)))
        tw = max(text_width(s, sz, b) for s, sz, _, b in specs)
        bw = w if w is not None else max(min_w, tw + 2 * pad)
        line_h = [19 if sz >= 13 else 17 for _, sz, _, _ in specs]
        bh = h if h is not None else max(44, sum(line_h) + 22)
        bx = x if x is not None else cx - bw / 2
        by = y if y is not None else cy - bh / 2
        b = Box(bx, by, bw, bh)
        self.front.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
        )
        total = sum(line_h)
        ty = b.cy - total / 2 + 14
        for (s, sz, color, bold), lh in zip(specs, line_h):
            self.text(b.cx, ty, s, sz, color, "middle", bold)
            ty += lh
        self._grow(b.r, b.b)
        return b

    def pill(self, cx, cy, label, kind="user", w=None):
        fill, stroke, sw = KINDS[kind]
        bw = w or max(110, text_width(label, 13, True) + 44)
        b = Box(cx - bw / 2, cy - 22, bw, 44)
        self.front.append(
            f'<rect x="{b.x:.1f}" y="{b.y:.1f}" width="{bw:.1f}" height="44" rx="22" fill="{fill}" stroke="{stroke}" stroke-width="{sw + 0.2}"/>'
        )
        self.text(b.cx, b.cy + 5, label, 13, TEXT, "middle", True)
        self._grow(b.r, b.b)
        return b

    def cylinder(self, cx, cy, label, color="#2563EB", w=None):
        bw = w or text_width(label) + 36
        x0, top, hgt = cx - bw / 2, cy - 30, 60
        self.front.append(
            f'<path d="M{x0:.1f},{top + 8:.1f} a{bw / 2:.1f},8 0 0,1 {bw:.1f},0 v{hgt - 16} a{bw / 2:.1f},8 0 0,1 {-bw:.1f},0 z" fill="#FFFFFF" stroke="{color}" stroke-width="1.4"/>'
        )
        self.front.append(
            f'<path d="M{x0:.1f},{top + 8:.1f} a{bw / 2:.1f},8 0 0,0 {bw:.1f},0" fill="none" stroke="{color}" stroke-width="1.4"/>'
        )
        self.text(cx, cy + 9, label)
        b = Box(x0, top, bw, hgt)
        self._grow(b.r, b.b)
        return b

    def decision(self, cx, cy, label, w=None, h=None):
        fill, stroke, sw = DECISION
        lines = label if isinstance(label, list) else [label]
        tw = max(text_width(s, 12.5) for s in lines)
        bw = w or max(130, tw * 1.75 + 30)
        bh = h or max(70, 26 + 18 * len(lines) * 1.6)
        pts = f"{cx},{cy - bh / 2} {cx + bw / 2},{cy} {cx},{cy + bh / 2} {cx - bw / 2},{cy}"
        self.front.append(f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
        ty = cy - (len(lines) - 1) * 9 + 4.5
        for s in lines:
            self.text(cx, ty, s, 12.5)
            ty += 18
        b = Box(cx - bw / 2, cy - bh / 2, bw, bh)
        self._grow(b.r, b.b)
        return b

    def area(self, x, y, w, h, label, color="blue"):
        fills = {
            "blue": ("#EFF6FF", "#93C5FD", "#1D4ED8"),
            "teal": ("#F0FDFA", "#5EEAD4", "#0F766E"),
            "purple": ("#F5F3FF", "#C4B5FD", "#6D28D9"),
            "orange": ("#FFF7ED", "#FDBA74", "#C2410C"),
            "gray": ("#F8FAFC", "#CBD5E1", "#334155"),
        }
        fill, stroke, tc = fills[color]
        self.back.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>')
        if label:
            self.text(x + 18, y + 24, label, 13, tc, "start", True, layer="back")
        self._grow(x + w, y + h)
        return Box(x, y, w, h)

    def lanes(self, names, heights, x=10, width=None, label_w=80, y=20, gap=10):
        """가로 칸. names: 칸 이름(줄바꿈은 \\n). 각 칸의 Box(내용 영역)를 돌려준다."""
        fills = [("#F8FAFC", "#E2E8F0"), ("#F0F7FF", "#DBEAFE"), ("#FAFAF5", "#EEEADB"), ("#F3FBF5", "#DCF3E3")]
        width = width or self.width - 2 * x
        out = []
        cy = y
        for i, (name, h) in enumerate(zip(names, heights)):
            bg, tab = fills[i % len(fills)]
            self.back.append(f'<rect x="{x}" y="{cy}" width="{width}" height="{h}" fill="{bg}" stroke="#CBD5E1"/>')
            self.back.append(f'<rect x="{x}" y="{cy}" width="{label_w}" height="{h}" fill="{tab}"/>')
            parts = name.split("\n")
            ty = cy + h / 2 - (len(parts) - 1) * 9 + 5
            for p in parts:
                self.text(x + label_w / 2, ty, p, 14, TEXT, "middle", True, layer="back")
                ty += 18
            out.append(Box(x + label_w, cy, width - label_w, h))
            cy += h + gap
        self._grow(x + width, cy - gap)
        return out

    # ---------- 선 ----------
    def _marker(self, color):
        self.markers.add(color)
        return f"url(#m{color[1:]})"

    def arrow(self, *pts, color="gray", dashed=False, both=False, head=True, width=1.6):
        c = COLORS.get(color, color)
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        attrs = f'd="{d}" fill="none" stroke="{c}" stroke-width="{width}"'
        if dashed:
            attrs += ' stroke-dasharray="6 4"'
        if head:
            attrs += f' marker-end="{self._marker(c)}"'
        if both:
            attrs += f' marker-start="{self._marker(c)}"'
        self.lines.append(f"<path {attrs}/>")
        for x, y in pts:
            self._grow(x, y)

    def elbow(self, a, b, color="gray", via="h", **kw):
        """a에서 b로 직각 한 번 꺾는 선. via='h'면 가로 먼저, 'v'면 세로 먼저."""
        mid = (b[0], a[1]) if via == "h" else (a[0], b[1])
        self.arrow(a, mid, b, color=color, **kw)

    def label(self, x, y, s, color="#334155", anchor="middle", bold=False, size=11.5):
        c = COLORS.get(color, color)
        self.text(x, y, s, size, c, anchor, bold)

    def badge(self, x, y, n, color="blue", r=11):
        c = COLORS.get(color, color)
        self.front.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{c}"/>')
        self.front.append(
            f'<text x="{x:.1f}" y="{y + 4:.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#FFFFFF">{n}</text>'
        )
        self._grow(x + r, y + r)

    def start_dot(self, x, y):
        self.front.append(f'<circle cx="{x}" cy="{y}" r="9" fill="{TEXT}"/>')

    def end_dot(self, x, y):
        self.front.append(f'<circle cx="{x}" cy="{y}" r="12" fill="#FFFFFF" stroke="{TEXT}" stroke-width="1.6"/>')
        self.front.append(f'<circle cx="{x}" cy="{y}" r="6" fill="{TEXT}"/>')
        self._grow(x + 12, y + 12)

    def legend(self, x, y, items):
        """items: (종류, 설명). 종류는 상자 종류, 'decision', 'dashed:<색>', 'line:<색>'."""
        cx = x
        for kind, desc in items:
            if kind == "decision":
                fill, stroke, _ = DECISION
                self.front.append(
                    f'<polygon points="{cx + 12},{y - 8} {cx + 24},{y} {cx + 12},{y + 8} {cx},{y}" fill="{fill}" stroke="{stroke}"/>'
                )
            elif kind.startswith(("dashed:", "line:")):
                c = COLORS[kind.split(":")[1]]
                dash = ' stroke-dasharray="6 4"' if kind.startswith("dashed") else ""
                self.front.append(f'<line x1="{cx}" y1="{y}" x2="{cx + 34}" y2="{y}" stroke="{c}" stroke-width="1.6"{dash}/>')
                cx += 10
            else:
                fill, stroke, _ = KINDS[kind]
                self.front.append(f'<rect x="{cx}" y="{y - 8}" width="24" height="16" rx="3" fill="{fill}" stroke="{stroke}"/>')
            self.text(cx + 32, y + 4, desc, 11.5, SUB, "start")
            cx += 32 + text_width(desc, 11.5) + 36

    # ---------- 저장 ----------
    def svg(self, pad=10) -> str:
        w = self.width or int(self.max_x + pad + 10)
        h = self.height or int(self.max_y + pad + 10)
        defs = "".join(
            f'<marker id="m{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
            for c in sorted(self.markers)
        )
        body = "\n  ".join(self.back + self.lines + self.front)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'font-family="{FONT_FAMILY}" font-size="13" fill="{TEXT}">\n'
            f"  <title>{escape(self.title)}</title>\n  <defs>{defs}</defs>\n"
            f'  <rect width="{w}" height="{h}" fill="#FFFFFF"/>\n'
            # 작은 글자의 쌍자음(빠, 뻐 등)에 Chrome 서브픽셀 렌더링 색이 번지는 것을 막는다
            f'  <g style="will-change:transform">\n  {body}\n  </g>\n</svg>\n'
        )

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.svg(), encoding="utf-8")


# ---------- 주고받는 순서 그림(시퀀스) ----------

PART_KINDS = {
    "user": ("#F8FAFC", "#64748B"),
    "app": ("#DBEAFE", "#2563EB"),
    "server": ("#FEF3C7", "#A16207"),
    "db": ("#CCFBF1", "#0D9488"),
    "ext": ("#EDE9FE", "#7C3AED"),
    "phone": ("#FFEDD5", "#EA580C"),
}


class Sequence:
    """참여자를 가로로 놓고, 위에서 아래로 메시지를 쌓는다.

    steps 항목:
      ("msg", 보내는 쪽, 받는 쪽, 글)        요청(실선)
      ("reply", 보내는 쪽, 받는 쪽, 글)      응답(점선)
      ("lost", 보내는 쪽, 받는 쪽, 글)       중간에 끊긴 응답(× 표시)
      ("self", 참여자, 글)                   자기 안에서 하는 일
      ("note", 첫 참여자, 끝 참여자, 글)      설명 상자
      ("block", 종류, [(조건, [steps]), ...])  조건에 따라 갈리는 묶음(종류: "조건", "선택")
    """

    def __init__(self, title, parts, steps, gap=None, width=1400, numbered=True):
        self.d = Diagram(title)
        self.parts = parts  # [(id, 이름, 종류)]
        self.steps = steps
        self.width = width
        self.numbered = numbered
        self.n = 0
        n = len(parts)
        names_w = [max(text_width(p[1], 13, True) + 36, 110) for p in parts]
        self.left = 30 + names_w[0] / 2
        self.right_room = 250 if self._has_self_on_last() else 30
        span = width - self.left - self.right_room - names_w[-1] / 2
        self.gap = gap or min(420, span / max(1, n - 1))
        self.xs = {p[0]: self.left + i * self.gap for i, p in enumerate(parts)}
        self.names_w = dict(zip([p[0] for p in parts], names_w))
        # 참여자가 적으면 그림 폭을 내용에 맞춘다
        self.width = min(width, int(self.xs[parts[-1][0]] + names_w[-1] / 2 + self.right_room))

    def _has_self_on_last(self):
        last = self.parts[-1][0]

        def walk(steps):
            for s in steps:
                if s[0] == "self" and s[1] == last:
                    return True
                if s[0] == "block" and any(walk(sub) for _, sub in s[2]):
                    return True
            return False

        return walk(self.steps)

    def _head(self, y):
        for pid, name, kind in self.parts:
            fill, stroke = PART_KINDS[kind]
            w = self.names_w[pid]
            x = self.xs[pid]
            rx = 22 if kind == "user" else 8
            self.d.front.append(
                f'<rect x="{x - w / 2:.1f}" y="{y}" width="{w:.1f}" height="44" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
            )
            self.d.text(x, y + 27, name, 13, TEXT, "middle", True)

    def _span_w(self, a, b):
        return abs(self.xs[a] - self.xs[b])

    def _msg(self, y, kind, a, b, s):
        xa, xb = self.xs[a], self.xs[b]
        span = abs(xb - xa)
        lines = wrap(s, max(120, span - 50), 12.5)
        top = y
        y += 17 * len(lines) + 4
        color = "#334155"
        sign = 1 if xb > xa else -1
        tx = (xa + xb) / 2
        if self.numbered:
            self.n += 1
            nx = xa + sign * 16
            self.d.badge(nx, y, self.n, "slate", r=9)
            start = xa + sign * 25
        else:
            start = xa
        for i, line in enumerate(lines):
            self.d.text(tx, top + 13 + 17 * i, line, 12.5, TEXT)
        if kind == "lost":
            mid = xa + sign * span * 0.7
            self.d.arrow((start, y), (mid, y), color=color, dashed=True, head=False, width=1.4)
            for dx, dy in ((-6, -6), (-6, 6)):
                self.d.lines.append(
                    f'<line x1="{mid - dx:.1f}" y1="{y + dy:.1f}" x2="{mid + dx:.1f}" y2="{y - dy:.1f}" stroke="#DC2626" stroke-width="2"/>'
                )
        else:
            self.d.arrow((start, y), (xb - sign * 2, y), color=color, dashed=(kind == "reply"), width=1.4)
        return y + 16

    def _self(self, y, a, s):
        x = self.xs[a]
        is_last = a == self.parts[-1][0]
        room = self.right_room - 40 if is_last else self.gap - 70
        lines = wrap(s, max(150, room), 12.5)
        h = 17 * len(lines) + 10
        if self.numbered:
            self.n += 1
            self.d.badge(x - 16, y + 12, self.n, "slate", r=9)
        self.d.arrow((x, y + 4), (x + 24, y + 4), (x + 24, y + h), (x + 3, y + h), color="#334155", width=1.4)
        for i, line in enumerate(lines):
            self.d.text(x + 32, y + 17 + 17 * i, line, 12.5, TEXT, "start")
        return y + h + 14

    def _note(self, y, a, b, s):
        xa, xb = sorted((self.xs[a], self.xs[b]))
        x0, x1 = xa - 70, xb + 70
        if a == b:
            x0, x1 = xa - 150, xa + 150
        if x0 < 10:
            x0, x1 = 10, x1 + (10 - x0)
        if x1 > self.width - 10:
            x0, x1 = x0 - (x1 - self.width + 10), self.width - 10
        lines = wrap(s, x1 - x0 - 28, 12)
        h = 16 * len(lines) + 16
        self.d.front.append(
            f'<rect x="{x0:.1f}" y="{y}" width="{x1 - x0:.1f}" height="{h}" rx="6" fill="#FFFBEB" stroke="#F59E0B" stroke-width="1.2"/>'
        )
        for i, line in enumerate(lines):
            self.d.text((x0 + x1) / 2, y + 20 + 16 * i, line, 12, "#78350F")
        return y + h + 14

    def _extent(self, steps):
        xs = []
        for s in steps:
            if s[0] in ("msg", "reply", "lost", "note"):
                xs += [self.xs[s[1]], self.xs[s[2]]]
            elif s[0] == "self":
                # 자기 안의 일은 글 끝까지 묶음 안에 들어가야 한다(_self와 같은 줄바꿈 폭)
                x = self.xs[s[1]]
                room = self.right_room - 40 if s[1] == self.parts[-1][0] else self.gap - 70
                tw = max(text_width(line, 12.5) for line in wrap(s[2], max(150, room), 12.5))
                xs += [x, x + 32 + tw - 40]  # 묶음은 오른쪽 끝에 60을 더하므로 글 뒤 여백이 20 남는다
            elif s[0] == "block":
                for _, sub in s[2]:
                    xs += list(self._extent(sub))
        return min(xs), max(xs)

    def _block(self, y, kind, sections):
        lo, hi = self._extent([st for _, sub in sections for st in sub])
        x0, x1 = lo - 60, min(hi + 60, self.width - 10)
        top = y
        y += 8
        seps = []
        for i, (cond, sub) in enumerate(sections):
            if i:
                seps.append(y)
                y += 6
            label_y = y + 14
            tag = kind if i == 0 else "아니면"
            cond_txt = f"[{cond}]"
            self.d.text(x0 + 12 + text_width(tag, 11.5, True) + 18, label_y, cond_txt, 11.5, "#6D28D9", "start", True)
            if i == 0:
                tw = text_width(tag, 11.5, True) + 14
                self.d.front.append(
                    f'<path d="M{x0},{top} h{tw:.1f} v14 l-6,6 h{-tw + 6:.1f} z" fill="#7C3AED"/>'
                )
                self.d.text(x0 + 7, top + 15, tag, 11.5, "#FFFFFF", "start", True)
            else:
                self.d.text(x0 + 12, label_y, tag, 11.5, "#6D28D9", "start", True)
            y += 24
            y = self._run(y, sub)
        y += 4
        self.d.back.append(
            f'<rect x="{x0:.1f}" y="{top}" width="{x1 - x0:.1f}" height="{y - top}" rx="6" fill="#FAF5FF" fill-opacity="0.6" stroke="#A78BFA" stroke-width="1.2"/>'
        )
        for sy in seps:
            self.d.back.append(
                f'<line x1="{x0:.1f}" y1="{sy}" x2="{x1:.1f}" y2="{sy}" stroke="#A78BFA" stroke-width="1.2" stroke-dasharray="5 4"/>'
            )
        return y + 12

    def _run(self, y, steps):
        for s in steps:
            k = s[0]
            if k in ("msg", "reply", "lost"):
                y = self._msg(y, k, s[1], s[2], s[3])
            elif k == "self":
                y = self._self(y, s[1], s[2])
            elif k == "note":
                y = self._note(y, s[1], s[2], s[3])
            elif k == "block":
                y = self._block(y, s[1], s[2])
        return y

    def render(self) -> Diagram:
        top = 16
        self._head(top)
        y = self._run(top + 64, self.steps)
        bottom = y + 6
        for pid in self.xs:
            x = self.xs[pid]
            self.d.back.insert(0, f'<line x1="{x:.1f}" y1="{top + 44}" x2="{x:.1f}" y2="{bottom}" stroke="#CBD5E1" stroke-width="1.4" stroke-dasharray="5 4"/>')
        self.d._grow(self.width - 10, bottom + 10)
        self.d.width = self.width
        return self.d
