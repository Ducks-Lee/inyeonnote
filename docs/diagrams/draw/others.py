"""구조 그림, 상태 그림, 기능 지도."""

from flowkit import Flow
from kit import COLORS, SUB, TEXT, Diagram, text_width, wrap

# ---------- 상태 그림 공용 ----------

STATE_KINDS = {"wait": "main", "done": "goal", "no": "alt", "exp": "warn", "fail": "warn"}


def condition_list(d: Diagram, x, y, items, title="번호별 조건", width=None, columns=1):
    """번호 동그라미와 조건 글. items: [(번호, 색, 본문, 보조 글 또는 "")]. columns: 목록을 나눌 열 수."""
    room = (width or 330) - 70
    rows = []
    for n, color, main, sub in items:
        ml = wrap(main, room, 13)
        sl = wrap(sub, room, 11.5) if sub else []
        rows.append((n, color, ml, sl))
    per = -(-len(rows) // columns)
    cols = [rows[i : i + per] for i in range(0, len(rows), per)]

    def col_w(col):
        return max(max(text_width(s, 13) for s in r[2] + [""]) for r in col) if col else 0

    def sub_w(col):
        return max([text_width(s, 11.5) for r in col for s in r[3]] or [0])

    widths = [int(max(col_w(c), sub_w(c)) + 74) for c in cols]
    if width and columns == 1:
        widths = [width]
    heights = [sum(19 * len(r[2]) + 17 * len(r[3]) + 16 for r in c) for c in cols]
    w = sum(widths) + 10 * (len(cols) - 1)
    h = 50 + max(heights)
    d.back.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#F8FAFC" stroke="#CBD5E1"/>')
    d.text(x + 18, y + 28, title, 13, TEXT, "start", True)
    cx = x
    for col, cw in zip(cols, widths):
        cy = y + 58
        for n, color, ml, sl in col:
            d.badge(cx + 28, cy - 4, n, color, r=10)
            ty = cy
            for s in ml:
                d.text(cx + 48, ty, s, 13, TEXT, "start")
                ty += 19
            for s in sl:
                d.text(cx + 48, ty - 2, s, 11.5, SUB, "start")
                ty += 17
            cy = ty + 16
        cx += cw + 10
    d._grow(x + w, y + h)
    return w, h


def state(d, x, y, w, h, title, sub, kind):
    lines = [title] + ([sub] if sub else [])
    return d.box(0, 0, lines, STATE_KINDS[kind], w=w, h=h, x=x, y=y, title_bold=True)


def num_arrow(d, pts, n, color, at=0.5, seg=None, dashed=False):
    """선을 긋고 번호 동그라미를 붙인다. seg: 동그라미를 둘 선분(기본: 가장 긴 선분)."""
    d.arrow(*pts, color=color, dashed=dashed, width=1.8)
    segs = list(zip(pts, pts[1:]))
    if seg is None:
        seg = max(range(len(segs)), key=lambda i: abs(segs[i][1][0] - segs[i][0][0]) + abs(segs[i][1][1] - segs[i][0][1]))
    (x0, y0), (x1, y1) = segs[seg]
    d.badge(x0 + (x1 - x0) * at, y0 + (y1 - y0) * at, n, color)


def start(d, x, y, label="시작"):
    d.start_dot(x, y)
    d.text(x, y + 30, label, 11.5, SUB)


def end(d, x, y, label="끝"):
    d.end_dot(x, y)
    d.text(x, y + 34, label, 11.5, SUB)


# ---------- 녹음 처리 상태 ----------


def recording_states():
    d = Diagram("회의 녹음 처리 상태 변화")
    B, G, S, O, R = "blue", "green", "slate", "orange", "#DC2626"
    start(d, 40, 200)
    t = state(d, 170, 170, 160, 60, "글로 바꾸는 중", "", "wait")
    s = state(d, 470, 170, 140, 60, "요약 중", "", "wait")
    c = state(d, 760, 170, 120, 60, "완료", "", "done")
    f = state(d, 470, 350, 140, 60, "실패", "", "fail")
    num_arrow(d, [(49, 200), (t.x, 200)], 1, B)
    num_arrow(d, [(t.r, 200), (s.x, 200)], 2, B)
    num_arrow(d, [(t.cx + 30, t.y), (t.cx + 30, 110), (c.cx - 20, 110), (c.cx - 20, c.y)], 3, G)
    num_arrow(d, [(s.r, 200), (c.x, 200)], 4, G)
    num_arrow(d, [(t.cx, t.b), (t.cx, 380), (f.x, 380)], 5, O, seg=1)
    num_arrow(d, [(s.cx - 25, s.b), (s.cx - 25, f.y)], 6, O)
    num_arrow(d, [(s.cx + 25, f.y), (s.cx + 25, s.b)], 7, B)
    num_arrow(d, [(c.cx + 20, c.y), (c.cx + 20, 70), (t.cx - 30, 70), (t.cx - 30, t.y)], 8, S)
    num_arrow(d, [(f.cx, f.b), (f.cx, 460), (t.cx - 40, 460), (t.cx - 40, t.b)], 9, S, seg=1)
    # 처리 중 메모
    d.back.append('<rect x="660" y="330" width="240" height="56" rx="6" fill="#F8FAFC" stroke="#94A3B8" stroke-dasharray="4 3"/>')
    d.text(780, 354, "처리 중(글로 바꾸는 중, 요약 중)에", 11.5, SUB)
    d.text(780, 372, "새 녹음을 올리면 거절한다", 11.5, SUB)
    condition_list(
        d,
        950,
        30,
        [
            (1, B, "서버가 올리기 완료 알림을 받고 파일과 한도를 확인함", ""),
            (2, B, "글로 바꾸기 끝", "서버의 임시 녹음 파일을 지움"),
            (3, G, "요약 기능이 꺼져 있음", ""),
            (4, G, "요약 끝", ""),
            (5, O, "오류, 또는 처리 중 서버가 다시 켜짐", ""),
            (6, O, "오류, 또는 처리 중 서버가 다시 켜짐", ""),
            (7, B, "[요약 다시 하기]", "글은 남고 요약만 실패했을 때"),
            (8, S, "새 녹음을 다시 올림", ""),
            (9, S, "새 녹음을 다시 올림", ""),
        ],
        width=360,
    )
    _ = R
    return d


# ---------- 교환 요청 상태 (요구사항) ----------


def exchange_request_states():
    d = Diagram("교환 요청 상태 변화")
    B, G, S, O = "blue", "green", "slate", "orange"
    start(d, 40, 240)
    w = state(d, 160, 210, 150, 60, "승인 기다림", "", "wait")
    ok = state(d, 480, 80, 130, 56, "교환 끝", "", "done")
    no = state(d, 480, 212, 130, 56, "거절됨", "", "no")
    ex = state(d, 480, 344, 130, 56, "만료", "", "exp")
    num_arrow(d, [(49, 240), (w.x, 240)], 1, B)
    num_arrow(d, [(w.cx - 30, w.y), (w.cx - 30, 160), (w.cx + 30, 160), (w.cx + 30, w.y)], 2, B, seg=1)
    d.arrow((w.r, 225), (390, 225), (390, ok.cy), (ok.x, ok.cy), color=G, width=1.8)
    d.badge(390, 175, 3, G)
    d.badge(440, ok.cy, 4, G)
    num_arrow(d, [(w.r, 240), (no.x, 240)], 5, S)
    d.arrow((w.r, 255), (390, 255), (390, ex.cy), (ex.x, ex.cy), color=O, width=1.8)
    d.badge(390, 310, 6, O)
    d.badge(440, ex.cy, 7, O)
    for b in (ok, no, ex):
        num_arrow(d, [(b.r, b.cy), (720, b.cy)], 8, S, at=0.45)
        end(d, 732, b.cy)
    condition_list(
        d,
        800,
        30,
        [
            (1, B, "한쪽이 [교환 요청]", ""),
            (2, B, "같은 상대에게 다시 요청", "내용과 기한만 새로 함"),
            (3, G, "받은 사람이 승인", ""),
            (4, G, "또는 받은 사람도 [교환 요청]", "서로 요청"),
            (5, S, "받은 사람이 거절", ""),
            (6, O, "7일 동안 그대로", ""),
            (7, O, "또는 보낸 사람이 공개 칸을 거둬", "이름도 회사도 남지 않음"),
            (8, S, "요청 기한이 지나고 30일 뒤 기록 삭제", ""),
        ],
        width=330,
    )
    return d


# ---------- 계정 삭제 상태 ----------


def account_deletion_states():
    d = Diagram("계정 삭제 상태 변화")
    B, G, S, O = "blue", "green", "slate", "orange"
    Y = 30  # 상태 상자 위쪽
    C = Y + 30  # 가운데 줄
    start(d, 40, C)
    on = state(d, 130, Y, 110, 60, "사용 중", "", "done")
    wait = state(d, 330, Y, 150, 60, "삭제 예정", "30일", "exp")
    gone = state(d, 570, Y, 120, 60, "완전 삭제", "", "no")
    mn = state(d, 780, Y, 170, 60, "최소 기록만 남음", "1년", "no")
    num_arrow(d, [(49, C), (on.x, C)], 1, B)
    num_arrow(d, [(on.r, C - 10), (wait.x, C - 10)], 2, O)
    num_arrow(d, [(wait.x, C + 15), (on.r, C + 15)], 3, G)
    num_arrow(d, [(wait.r, C), (gone.x, C)], 4, S)
    num_arrow(d, [(gone.r, C), (mn.x, C)], 5, S)
    num_arrow(d, [(mn.r, C), (1028, C)], 6, S)
    end(d, 1040, C)
    condition_list(
        d,
        20,
        140,
        [
            (1, B, "구글 계정으로 처음 로그인", ""),
            (2, O, "앱의 [계정 삭제]나 웹 삭제 페이지", "모든 폰의 로그인이 바로 끝남"),
            (3, G, "30일 안에 같은 구글 계정으로 로그인해 [되살리기]", ""),
            (4, S, "30일 뒤 서버 정리 작업이 모두 지움", ""),
            (5, S, "구글 계정 지문과 그달 인식 횟수만 남김", ""),
            (6, S, "1년 뒤 파기", ""),
        ],
        columns=2,
    )
    return d


# ---------- 모듈 안 계층 ----------


def module_layers():
    f = Flow("모듈 안 계층과 부르는 방향", col_gap=70, max_w=220, y0=60)
    f.legend_on = False
    f.node("O", 0, 0, "다른 모듈", "alt")
    f.node("G", 1, 0, ["공개 인터페이스", "밖에 보여 줄 것만 내보냄"], "screen")
    f.node("P", 1, 1, ["표현", "요청을 받고 형식만 검사"])
    f.node("A", 2, 1, ["응용", "한 작업의 순서를 조립"])
    f.node("D", 3, 1, ["도메인", "규칙, 계산, 저장소 인터페이스"], "main")
    f.node("I", 3, 2, ["인프라", "DB, 외부 서비스 연결"])
    f.node("S", 1, 3, ["shared/", "설정, DB 연결, 오류 형식"], "alt")
    f.gap_after_col(0, 110)
    f.gap_after_row(2, 50)
    f.edge("O", "G", "공개 인터페이스만\n가져다 쓴다")
    f.edge("P", "A")
    f.edge("A", "D")
    f.edge("P", "D", frm="b:30", to="b:-40", via=lambda b: [(b["P"].cx + 30, b["P"].b + 22), (b["D"].cx - 40, b["P"].b + 22)])
    f.edge("I", "D")
    f.edge("P", "S", frm="b:-30", to="t:-30", dashed=True)
    f.edge("I", "S", frm="b", to="r", dashed=True)
    d = f.render()
    bx = [f.boxes[k] for k in "GPADI"]
    x0, y0 = min(b.x for b in bx) - 24, min(b.y for b in bx) - 44
    x1, y1 = max(b.r for b in bx) + 24, max(b.b for b in bx) + 20
    d._grow(x1, y1)
    d.back.insert(0, f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" rx="10" fill="#EFF6FF" stroke="#93C5FD" stroke-width="1.4"/>')
    d.text(x0 + 18, y0 + 26, "기능 모듈 하나 (예: 명함)", 13, "#1D4ED8", "start", True, layer="back")
    d.legend(20, d.max_y + 34, [("line:gray", "부른다 (화살표 방향으로)"), ("dashed:gray", "공용 부분을 가져다 쓴다")])
    return d


# ---------- 기능 지도 ----------

FEATURES = [
    ("계정", [("구글 로그인", "phone"), ("계정 삭제 (앱, 웹)", "impl")]),
    (
        "명함",
        [
            ("직접 입력", "phone"),
            ("촬영 인식, 펜 글씨 메모", "phone"),
            ("같은 사람 합치기", "phone"),
            ("폰 연락처에 저장, 다른 앱에서 받은 글을 메모로", "impl"),
            ("내 명함도 촬영으로 입력", "impl"),
        ],
    ),
    ("회의 기록", [("회의 기록, 폰 캘린더 일정", "phone"), ("녹음 요약", "phone"), ("운영용 음성 인식", "todo")]),
    ("명함 교환", [("NFC로 서로 주고받기", "phone"), ("QR, 링크, 웹 명함", "phone"), ("NFC 같은 화면 교환", "todo")]),
    ("인맥 관리", [("오래 연락 안 한 사람 알림", "impl"), ("연락 기록, 관계 분류, 통계", "impl"), ("공지", "impl"), ("전화 자동 기록", "todo")]),
    ("설정과 내보내기", [("화면 모드", "phone"), ("파일로 내보내기", "phone"), ("톱니바퀴 설정 화면", "impl")]),
]
STATUS = {
    "phone": ("#DCFCE7", "#16A34A", ""),
    "impl": ("#FEF9C3", "#CA8A04", ""),
    "todo": ("#F1F5F9", "#94A3B8", ' stroke-dasharray="5 4"'),
}


def feature_map():
    d = Diagram("기능 영역 지도")
    item_w = 180
    gap = 34
    col_w = item_w + 20
    n = len(FEATURES)
    total = n * col_w + (n - 1) * gap
    x0 = 20
    root_y = 20
    root = d.pill(x0 + total / 2, root_y + 22, "인연노트", "main", w=150)
    cat_y = 120
    bus_y = 88
    d.arrow((root.cx, root.b), (root.cx, bus_y), head=False)
    xs = [x0 + i * (col_w + gap) for i in range(n)]
    d.arrow((xs[0] + col_w / 2, bus_y), (xs[-1] + col_w / 2, bus_y), head=False)
    for x, (cat, items) in zip(xs, FEATURES):
        cx = x + col_w / 2
        d.arrow((cx, bus_y), (cx, cat_y))
        cb = d.box(cx, 0, cat, "screen", w=col_w, h=40, y=cat_y, title_bold=True)
        trunk = x + 14
        y = cb.b + 16
        for label, st in items:
            lines = wrap(label, item_w - 24, 12.5)
            h = 18 * len(lines) + 16
            bx = x + 20
            fill, stroke, dash = STATUS[st]
            d.front.append(f'<rect x="{bx}" y="{y}" width="{item_w}" height="{h}" rx="6" fill="{fill}" stroke="{stroke}" stroke-width="1.3"{dash}/>')
            for i, s in enumerate(lines):
                d.text(bx + item_w / 2, y + 22 + 18 * i, s, 12.5)
            d.lines.append(f'<path d="M{trunk},{y + h / 2} H{bx}" fill="none" stroke="{COLORS["slate"]}" stroke-width="1.3"/>')
            last = y + h / 2
            y += h + 10
            d._grow(bx + item_w, y)
        d.lines.append(f'<path d="M{trunk},{cb.b} V{last}" fill="none" stroke="{COLORS["slate"]}" stroke-width="1.3"/>')
    ly = d.max_y + 24
    lx = 20
    for st, desc in (("phone", "폰 확인함"), ("impl", "구현됨"), ("todo", "미구현")):
        fill, stroke, dash = STATUS[st]
        d.front.append(f'<rect x="{lx}" y="{ly - 8}" width="24" height="16" rx="3" fill="{fill}" stroke="{stroke}"{dash}/>')
        d.text(lx + 32, ly + 4, desc, 11.5, SUB, "start")
        lx += 32 + text_width(desc, 11.5) + 36
    return d


ALL = {
    "overview/module-layers": module_layers,
    "overview/recording-states": recording_states,
    "requirements/02-feature-map": feature_map,
    "requirements/03-exchange-request-states": exchange_request_states,
    "requirements/04-account-deletion-states": account_deletion_states,
}
