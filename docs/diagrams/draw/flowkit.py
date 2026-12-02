"""흐름도 부품: 상자를 (열, 행) 칸에 놓고 직각 선으로 잇는다."""

from __future__ import annotations

from html import escape

from kit import COLORS, Diagram, text_width, wrap


class Flow:
    """node(id, 열, 행, 글, kind)
        글: 문자열 하나, 또는 [본문, 보조 글, ...]. 길면 max_w에서 줄을 나눈다.
        kind: 상자 종류(user, screen, main, goal, alt, warn, server ...), "decision"(판단 마름모),
              "start"(시작 알약), "end"(끝 알약)
    edge(a, b, 글, frm, to, via, color, dashed)
        frm/to: 상자의 변(r 오른쪽, l 왼쪽, t 위, b 아래). 비우면 위치를 보고 고른다.
        via: 꺾이는 점 목록. 되돌아가는 선처럼 직접 길을 정할 때 쓴다.
    """

    def __init__(self, title, col_gap=70, row_gap=46, max_w=250, x0=20, y0=20):
        self.d = Diagram(title)
        self.nodes: dict = {}
        self.edges: list = []
        self.col_gap, self.row_gap, self.max_w = col_gap, row_gap, max_w
        self.x0, self.y0 = x0, y0
        self.col_extra: dict = {}
        self.row_extra: dict = {}
        self.boxes: dict = {}
        self.cx: dict = {}
        self.cy: dict = {}
        self.legend_on = True

    def node(self, nid, col, row, text, kind="user", w=None, dx=0, dy=0):
        lines = text if isinstance(text, list) else [text]
        self.nodes[nid] = dict(col=col, row=row, lines=lines, kind=kind, w=w, dx=dx, dy=dy)

    def edge(self, a, b, text="", frm=None, to=None, via=None, color="gray", dashed=False, lx=None, ly=None, anchor=None, seg=0, ldy=0):
        """seg: 글을 붙일 선분 번호(0 첫 선분, -1 마지막 선분)."""
        self.edges.append(dict(a=a, b=b, text=text, frm=frm, to=to, via=via, color=color, dashed=dashed, lx=lx, ly=ly, anchor=anchor, seg=seg, ldy=ldy))

    def gap_after_col(self, col, extra):
        self.col_extra[col] = extra

    def gap_after_row(self, row, extra):
        self.row_extra[row] = extra

    # ---------- 크기 ----------
    def _size(self, n):
        kind = n["kind"]
        if kind == "decision":
            lines = [p for s in n["lines"] for p in wrap(s, 150, 12.5)]
            n["wrapped"], n["main_n"] = lines, len(lines)
            tw = max(text_width(s, 12.5) for s in lines)
            return max(120, tw * 1.6 + 24), max(64, 30 * len(lines) + 20)
        if kind in ("start", "end"):
            n["wrapped"], n["main_n"] = n["lines"][:1], 1
            return max(100, text_width(n["lines"][0], 13, True) + 44), 44
        bold = kind in ("main", "goal")
        room = (n["w"] - 36) if n["w"] else self.max_w
        main = wrap(n["lines"][0], room, 13, bold)
        subs = [p for s in n["lines"][1:] for p in wrap(s, room, 11.5)]
        n["wrapped"], n["main_n"] = main + subs, len(main)
        widths = [text_width(s, 13, bold) for s in main] + [text_width(s, 11.5) for s in subs]
        w = n["w"] or max(96, max(widths) + 36)
        h = max(44, 19 * len(main) + 17 * len(subs) + 22)
        return w, h

    # ---------- 그리기 ----------
    def render(self) -> Diagram:
        for n in self.nodes.values():
            n["W"], n["H"] = self._size(n)
        cols = sorted({n["col"] for n in self.nodes.values()})
        rows = sorted({n["row"] for n in self.nodes.values()})
        cw = {c: max(n["W"] for n in self.nodes.values() if n["col"] == c) for c in cols}
        rh = {r: max(n["H"] for n in self.nodes.values() if n["row"] == r) for r in rows}
        x = self.x0
        for c in cols:
            self.cx[c] = x + cw[c] / 2
            x += cw[c] + self.col_gap + self.col_extra.get(c, 0)
        y = self.y0
        for r in rows:
            self.cy[r] = y + rh[r] / 2
            y += rh[r] + self.row_gap + self.row_extra.get(r, 0)
        for nid, n in self.nodes.items():
            self.boxes[nid] = self._draw(n, self.cx[n["col"]] + n["dx"], self.cy[n["row"]] + n["dy"])
        for e in self.edges:
            self._edge(e)
        if self.legend_on:
            self._legend()
        return self.d

    LEGEND = [
        ("user", "사용자 행동"),
        ("screen", "화면 반응"),
        ("main", "중요한 단계"),
        ("decision", "판단"),
        ("alt", "실패, 다른 길"),
        ("warn", "주의"),
        ("server", "서버 처리"),
        ("goal", "끝나는 곳"),
        ("end", "끝나는 곳"),
    ]

    def _legend(self):
        used = {n["kind"] for n in self.nodes.values()}
        items, seen = [], set()
        for kind, desc in self.LEGEND:
            if kind in used and desc not in seen:
                seen.add(desc)
                items.append(("main" if kind == "start" else "goal" if kind == "end" else kind, desc))
        self.d.legend(self.x0, self.d.max_y + 30, items)

    def _draw(self, n, px, py):
        d = self.d
        lines, main_n = n["wrapped"], n["main_n"]
        if n["kind"] == "decision":
            return d.decision(px, py, lines, w=n["W"], h=n["H"])
        if n["kind"] in ("start", "end"):
            return d.pill(px, py, lines[0], "main" if n["kind"] == "start" else "goal", w=n["W"])
        # box(): 첫 줄 본문, 나머지 보조 글. 본문이 여러 줄이면 둘째 줄부터 "**"로 본문 크기 유지
        spec = [s if i == 0 or i >= main_n else "**" + s + "**" for i, s in enumerate(lines)]
        bold = n["kind"] in ("main", "goal")
        return d.box(px, py, spec, n["kind"], w=n["W"], h=n["H"], title_bold=bold, bold_main=bold)

    @staticmethod
    def _pt(b, side):
        """side: "r", "l", "t", "b". "r:8"처럼 쓰면 변의 가운데에서 8만큼 옮긴 점."""
        name, _, off = side.partition(":")
        off = float(off or 0)
        return {"r": b.right(off), "l": b.left(off), "t": b.top(off), "b": b.bottom(off)}[name]

    @staticmethod
    def _auto_sides(A, B):
        dx, dy = B.cx - A.cx, B.cy - A.cy
        if abs(dy) < 4:
            return ("r", "l") if dx > 0 else ("l", "r")
        if abs(dx) < 4:
            return ("b", "t") if dy > 0 else ("t", "b")
        if dy > 0:
            return ("b", "t")
        return ("r", "b") if dx > 0 else ("l", "b")

    def _edge(self, e):
        A, B = self.boxes[e["a"]], self.boxes[e["b"]]
        frm, to = e["frm"], e["to"]
        if not frm or not to:
            af, at = self._auto_sides(A, B)
            frm, to = frm or af, to or at
        p0, p1 = self._pt(A, frm), self._pt(B, to)
        via = e["via"](self.boxes) if callable(e["via"]) else e["via"]
        if via:
            pts = [p0, *via, p1]
        else:
            h0, h1 = frm[0] in "lr", to[0] in "lr"
            if h0 and h1:
                mx = (p0[0] + p1[0]) / 2
                pts = [p0, p1] if abs(p0[1] - p1[1]) < 1 else [p0, (mx, p0[1]), (mx, p1[1]), p1]
            elif not h0 and not h1:
                my = (p0[1] + p1[1]) / 2
                pts = [p0, p1] if abs(p0[0] - p1[0]) < 1 else [p0, (p0[0], my), (p1[0], my), p1]
            elif h0:
                pts = [p0, (p1[0], p0[1]), p1]
            else:
                pts = [p0, (p0[0], p1[1]), p1]
        clean = [pts[0]]
        for p in pts[1:]:
            if abs(p[0] - clean[-1][0]) > 0.5 or abs(p[1] - clean[-1][1]) > 0.5:
                clean.append(p)
        self.d.arrow(*clean, color=e["color"], dashed=e["dashed"])
        if e["text"]:
            self._label(e, clean)

    def _label(self, e, pts):
        i = e["seg"] if e["seg"] >= 0 else len(pts) - 1 + e["seg"]
        a, b = pts[i], pts[i + 1]
        lines = e["text"].split("\n")
        tw = max(text_width(s, 11.5) for s in lines)
        if e["lx"] is not None:
            x, y, anchor = e["lx"], e["ly"], e["anchor"] or "middle"
        elif abs(a[1] - b[1]) < 1:  # 가로 선: 선 위
            x, y, anchor = (a[0] + b[0]) / 2, a[1] - 7 - 15 * (len(lines) - 1), "middle"
            if abs(b[0] - a[0]) < tw + 16:
                x, anchor = a[0] + (6 if b[0] > a[0] else -6), "start" if b[0] > a[0] else "end"
        else:  # 세로 선: 선 오른쪽
            x, anchor = a[0] + 8, "start"
            y = a[1] + 19 if b[1] > a[1] else a[1] - 10 - 15 * (len(lines) - 1)
        c = COLORS.get(e["color"], e["color"])
        label_c = "#334155" if e["color"] == "gray" else c
        for i, s in enumerate(lines):
            w = text_width(s, 11.5)
            left = x - w / 2 if anchor == "middle" else x if anchor == "start" else x - w
            yy = y + 15 * i + e["ldy"]
            self.d.lines.append(f'<rect x="{left - 3:.1f}" y="{yy - 12:.1f}" width="{w + 6:.1f}" height="16" fill="#FFFFFF" fill-opacity="0.92"/>')
            anchor_attr = "" if anchor == "start" else f' text-anchor="{anchor}"'
            self.d.lines.append(f'<text x="{x:.1f}" y="{yy:.1f}"{anchor_attr} font-size="11.5" fill="{label_c}">{escape(s)}</text>')
            self.d._grow(left + w + 3, yy + 4)
