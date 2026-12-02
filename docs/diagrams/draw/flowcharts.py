"""흐름 문서의 사용자 행동 그림(흐름도).

via=lambda b: [...] 의 b는 배치가 끝난 상자들이다. b["D"].r 은 D 상자의 오른쪽 끝, .cx/.cy 는 가운데.
"""

from flowkit import Flow


def f01_01():
    f = Flow("처음 설치와 로그인의 사용자 행동", col_gap=56, max_w=220, x0=40)
    f.node("A", 0, 0, "앱 켜기", "start")
    f.node("B", 1, 0, "폰에 저장된 로그인이\n아직 유효한가", "decision")
    f.node("C", 1, 1, "구글 계정으로 로그인 누르기")
    f.node("D", 1, 2, "계정 고르기", "decision")
    f.node("F", 0, 2, "구글 계정 추가 화면", "screen")
    f.node("E", 1, 3, "서버 확인 결과", "decision")
    f.node("H", 0, 3, "다시 시도 안내", "alt")
    f.node("G", 2, 3, ["명함 목록", "첫 화면"], "main")
    f.node("M", 2, 4, ["[교환] 탭에서 내 명함 만들기", "QR·NFC 교환 (5번)"])
    f.node("N", 3, 3, "등록한 명함이 있나", "decision")
    f.node("P", 3, 4, "안내 문구를 보고 「명함 추가」 누르기")
    f.node("Q", 3, 5, ["첫 명함 등록", "촬영 (2번) 또는 직접 입력 (3번)"])
    f.node("R", 4, 3, ["명함 쓰기, 회의 기록, 인맥 관리로", "전체 사용자 여정"], "goal")
    f.edge("A", "B")
    f.edge("B", "G", "예", frm="r", to="t")
    f.edge("B", "C", "아니오 (처음이거나 만료)")
    f.edge("C", "D")
    f.edge("D", "E", "고름")
    f.edge("D", "F", "폰에 계정 없음", frm="l", to="r")
    f.edge("F", "C", frm="t", to="l:8")
    f.edge("D", "C", "취소", frm="r", to="r:8", via=lambda b: [(b["D"].r + 26, b["D"].cy), (b["D"].r + 26, b["C"].cy + 8)])
    f.edge("E", "H", "연결 실패", frm="l", to="r")
    f.edge("H", "C", frm="l", to="l:-8", via=lambda b: [(18, b["H"].cy), (18, b["C"].cy - 8)])
    f.edge("E", "G", "성공")
    f.edge("G", "M")
    f.edge("G", "N")
    f.edge("N", "R", "있음")
    f.edge("N", "P", "없음 (처음 씀)")
    f.edge("P", "Q")
    f.edge("Q", "R", frm="r", to="b")
    return f


def f02_01():
    f = Flow("명함 촬영 등록의 사용자 행동", col_gap=52, max_w=205)
    f.node("A", 0, 0, "명함 추가 화면에서 「명함 촬영」 누르기")
    f.node("S", 1, 0, "구글 문서 스캐너를\n쓸 수 있나", "decision")
    f.node("B", 2, 0, ["스캐너 화면에서 명함 찍기", "테두리를 찾아 잘라 줌"], "screen")
    f.node("A2", 0, 1, "「사진에서 고르기」 누르기")
    f.node("G", 1, 1, "사진 선택기에서 명함 사진 고르기", "screen")
    f.node("C", 3, 1, ["읽는 중 표시", "입력 칸 잠금"], "screen")
    f.node("D", 3, 2, "결과", "decision")
    f.node("R", 2, 2, ["「다시 시도」", "같은 사진을 그대로 다시 보내기"], "alt")
    f.node("E", 4, 2, ["인식 결과가 칸에 채워짐", "인쇄 글자는 각 칸에, 펜 글씨는 「손글씨 메모」 칸에", "칸에 못 넣은 글자(팩스 등)는 메모 칸에"], "main", w=300)
    f.node("F", 3, 3, "안내를 보고 직접 입력", "alt")
    f.node("H", 4, 3, "틀린 칸 고치기")
    f.node("I", 4, 4, "저장 누르기")
    f.node("J", 4, 5, "명함 상세 화면", "end")
    f.edge("A", "S")
    f.edge("S", "B", "예")
    f.edge("S", "G", "아니오")
    f.edge("A2", "G")
    f.edge("B", "C", frm="r", to="t")
    f.edge("G", "C")
    f.edge("C", "D")
    f.edge("D", "E", "성공")
    f.edge("D", "R", "연결 끊김,\n일시 오류", frm="l", to="r")
    f.edge("R", "C", frm="t", to="l:18")
    f.edge("D", "F", "읽지 못함, 기능 꺼짐,\n한도 초과")
    f.edge("E", "H")
    f.edge("H", "I")
    f.edge("F", "I", frm="b", to="l")
    f.edge("I", "J")
    return f


def f03_01():
    f = Flow("직접 입력 등록, 수정, 삭제의 사용자 행동", col_gap=56, max_w=230)
    # 등록
    f.node("A", 0, 0, "명함 목록", "start")
    f.node("B", 1, 0, "명함 추가 누르기")
    f.node("C", 2, 0, ["이름, 회사, 전화번호 여러 개 등 입력", "메모 칸에 쓴 내용은 첫 메모가 됨"])
    f.node("D", 3, 0, "저장 누르기")
    f.node("E", 4, 0, "서버 응답", "decision")
    f.node("F", 5, 0, "새 명함의 상세 화면", "goal")
    f.node("G", 3, -1, "틀린 칸 옆에 이유 표시", "alt")
    f.node("H", 3, 1, ["오류 문구", "저장을 다시 누르면 같은 요청으로 다시 보냄"], "alt")
    f.gap_after_col(4, 40)
    # 수정
    f.node("I", 0, 2, "명함 하나 누르기")
    f.node("J", 1, 2, "상세 화면", "screen")
    f.node("K", 2, 2, "수정 누르기")
    f.node("L", 3, 2, ["명함 항목을 고치고 저장", "메모는 여기서 고치지 않음"])
    f.node("M", 4, 2, "서버 응답", "decision")
    f.node("N", 5, 2, ["다시 불러오기 안내", "고치던 내용은 남김"], "alt")
    f.node("O", 4, 3, ["오류 문구", "수정 화면에 남음"], "alt")
    # 삭제
    f.node("Q", 1, 3, "삭제 누르기")
    f.node("S", 1, 4, "확인 창", "decision")
    f.node("T", 2, 4, "서버 응답", "decision")
    f.node("A2", 3, 4, "명함 목록", "end")
    f.node("U", 2, 5, "상세 화면에 오류 문구", "alt")
    f.edge("A", "B")
    f.edge("B", "C")
    f.edge("C", "D")
    f.edge("D", "E")
    f.edge("E", "F", "성공")
    f.edge("E", "G", "입력 오류", frm="t", to="r")
    f.edge("G", "C", frm="l", to="t")
    f.edge("E", "H", "연결 실패", frm="b", to="r")
    f.edge("H", "D", frm="t", to="b")
    f.edge("A", "I")
    f.edge("I", "J")
    f.edge("J", "K")
    f.edge("K", "L")
    f.edge("L", "M")
    f.edge("M", "N", "다른 곳에서\n먼저 고침")
    f.edge("N", "L", frm="b", to="b", via=lambda b: [(b["N"].cx, b["O"].b + 18), (b["L"].cx, b["O"].b + 18)])
    f.edge("M", "O", "그사이 지워짐")
    f.edge("M", "J", "성공", frm="t", to="t", via=lambda b: [(b["M"].cx, b["J"].y - 22), (b["J"].cx, b["J"].y - 22)])
    f.edge("J", "Q")
    f.edge("Q", "S")
    f.edge("S", "T", "삭제")
    f.edge(
        "S",
        "J",
        "취소",
        frm="l",
        to="l:12",
        via=lambda b: [(min(b["Q"].x, b["S"].x, b["J"].x) - 18, b["S"].cy), (min(b["Q"].x, b["S"].x, b["J"].x) - 18, b["J"].cy + 12)],
    )
    f.edge("T", "A2", "성공, 이미 지워짐")
    f.edge("T", "U", "연결 실패")
    return f


def f03_04():
    f = Flow("메모 추가, 수정, 삭제의 사용자 행동", col_gap=56, max_w=230)
    f.node("A", 0, 0, ["명함 상세 화면", "메모 목록"], "screen")
    f.node("B", 1, 0, "메모 추가 누르기")
    f.node("C", 2, 0, "메모 창에 내용 입력 후 저장")
    f.node("D", 3, 0, "서버 응답", "decision")
    f.node("E", 3, -1, "창에 이유 표시", "alt")
    f.node("Z1", 4, 0, ["명함 상세 화면", "메모가 목록에 보임"], "goal")
    f.node("F", 1, 1, "메모의 수정 누르기")
    f.node("G", 2, 1, "메모 창에서 고치고 저장")
    f.node("H", 3, 1, "서버 응답", "decision")
    f.node("Z2", 4, 1, ["명함 상세 화면", "고친 메모가 보임"], "goal")
    f.node("I", 3, 2, ["입력하던 내용은 창에 남고", "다른 곳에서 고친 최신 내용을 함께 보여 줌"], "alt")
    f.node("J", 1, 3, "메모의 삭제 누르기")
    f.node("K", 2, 3, "확인 창", "decision")
    f.node("Z3", 3, 3, ["명함 상세 화면", "삭제를 누르면 메모가 빠짐"], "goal")
    f.edge("A", "B")
    f.edge("B", "C")
    f.edge("C", "D")
    f.edge("D", "Z1", "성공")
    f.edge("D", "E", "입력 오류, 개수 초과", frm="t", to="b")
    f.edge("E", "C", frm="l", to="t")
    f.edge("A", "F", frm="b", to="l")
    f.edge("A", "J", frm="b", to="l")
    f.edge("F", "G")
    f.edge("G", "H")
    f.edge("H", "Z2", "성공")
    f.edge("H", "I", "다른 곳에서 먼저 고침")
    f.edge("I", "G", frm="l", to="b")
    f.edge("J", "K")
    f.edge("K", "Z3", "삭제, 취소")
    return f


def f04_01():
    f = Flow("회의 기록과 캘린더의 사용자 행동", col_gap=56, max_w=220)
    f.node("A", 1, -1, "명함 목록에서 참석자 고르기", "start")
    f.node("B", 1, 0, "기록 방법", "decision")
    f.node("D", 2, 0, "제목, 시간, 내용 입력")
    f.node("E", 1, 1, ["녹음 안내 확인", "외부 서비스로 보내져 글로 바뀌고 요약됨, 보관 기간"], "screen")
    f.node("F", 2, 1, "녹음 → 요약 확인·고치기")
    f.node("G", 3, 0, "캘린더에도 쓸까", "decision")
    f.node("I", 4, 0, "저장 (회의 기록만)")
    f.node("H", 3, 1, ["캘린더 고르기", "계정 이름과 캘린더 이름 표시", "폰 전용 캘린더엔 '이 폰에만 저장됨'", "요약 넣기는 고를 때만"], "screen")
    f.node("I2", 4, 1, "저장")
    f.node("J", 5, 0, "결과 표시", "screen")
    f.node("J2", 5, 1, ["결과 두 줄", "앱 저장, 캘린더 쓰기 각각 성공 여부"], "screen")
    f.node("K", 5, 2, "명함 화면에서 그 사람과 한 회의 목록 보기", "goal")
    f.gap_after_col(3, 70)
    f.edge("A", "B")
    f.edge("B", "D", "직접 쓰기")
    f.edge("B", "E", "녹음")
    f.edge("E", "F")
    f.edge("D", "G")
    f.edge("F", "G", frm="r", to="l:14", via=lambda b: [(b["H"].x - 20, b["F"].cy), (b["H"].x - 20, b["G"].cy + 14)])
    f.edge("G", "I", "아니오, 권한 거부,\n쓸 캘린더 없음")
    f.edge("G", "H", "예")
    f.edge("H", "I2")
    f.edge("I", "J")
    f.edge("I2", "J2")
    f.edge("J2", "K")
    f.edge("J", "K", frm="r", to="r", via=lambda b: [(b["K"].r + 20, b["J"].cy), (b["K"].r + 20, b["K"].cy)])
    return f


def f05_01():
    f = Flow("내 전자명함 만들기의 사용자 행동", col_gap=50, max_w=200)
    f.node("A", 0, 0, "[교환] 탭의 [내 명함 열기]", "start")
    f.node("B", 1, 0, ["칸 채우기", "이름, 회사, 부서, 직함, 전화번호, 이메일, 주소, 홈페이지, 주요 경력, 관심사"])
    f.node("C", 2, 0, ["칸마다 공개·비공개 고르기", "처음에는 이름, 회사, 직함, 사진만 공개"])
    f.node("D", 3, 0, "[저장]")
    f.node("E", 4, 0, "QR과 [링크 보내기], [링크 새로 만들기]가 보임", "goal")
    f.node("F", 4, 1, "이전 링크와 QR은 바로 열리지 않음", "warn")
    f.node("G", 3, 1, ["[사진 고르기]로 얼굴 사진이나 로고 한 장", "사진 고르기 창, 저장소 권한 필요 없음"])
    f.node("H", 3, 2, ["가운데 정사각형으로 잘라 올림", "[사진 바꾸기], [사진 지우기]"], "screen")
    f.edge("A", "B")
    f.edge("B", "C")
    f.edge("C", "D")
    f.edge("D", "E")
    f.edge("E", "F", "링크 새로 만들기")
    f.edge("D", "G")
    f.edge("G", "H")
    return f


def f05_02():
    f = Flow("QR과 링크로 교환하는 사용자 행동", col_gap=52, max_w=195)
    f.node("A", 0, 0, ["A가 [내 명함] 화면의 QR을 보여 줌", "또는 [링크 보내기]"])
    f.node("B", 1, 0, "B의 폰", "decision")
    f.node("C", 2, 0, ["B가 명함 목록 위 [QR 읽기]", "카메라 권한 필요 없음", "링크를 받았으면 누르면 바로 인연노트가 열림"])
    f.node("D", 1, 1, ["B 폰 카메라로 읽으면 웹 명함 페이지가 열림", "공개한 칸만 보이고 [연락처에 저장]만 됨"], "alt")
    f.node("E", 3, 0, ["인연노트 안 미리보기", "A의 공개 칸"], "screen")
    f.node("F", 4, 0, ["B가 [교환 요청]", "B의 공개 명함이 함께 감"])
    f.node("G", 4, 1, ["A가 인연노트를 열면 명함 목록 위에", "'받은 교환 요청 N건'"], "screen")
    f.node("H", 4, 2, "A의 선택", "decision")
    f.node("I", 3, 2, ["A 목록에 B 명함, B 목록에 A 명함", "공개한 사진은 받은 명함에 복사본으로", "양쪽 연락 기록에 '명함 교환'"], "goal")
    f.node("J", 3, 3, ["끝", "B는 다시 요청할 수 있음"], "alt")
    f.node("K", 4, 3, "요청 만료", "warn")
    f.gap_after_row(2, 30)
    f.edge("A", "B")
    f.edge("B", "C", "인연노트 있음")
    f.edge("B", "D", "인연노트 없음")
    f.edge("C", "E")
    f.edge("E", "F")
    f.edge("F", "G")
    f.edge("G", "H")
    f.edge("H", "I", "승인")
    f.edge("H", "J", "거절", frm="b", to="t", via=lambda b: [(b["H"].cx, b["H"].b + 22), (b["J"].cx, b["H"].b + 22)], seg=-1)
    f.edge("H", "K", "7일 동안 그대로", frm="b", to="t", ldy=8)
    return f


def f06_01():
    f = Flow("무료 한도 초과의 사용자 행동", col_gap=56, max_w=300)
    f.node("A", 0, 0, "명함 촬영", "start")
    f.node("B", 1, 0, "서버 판단", "decision")
    f.node("C", 2, 0, "평소처럼 인식 결과 화면", "goal")
    f.node("D", 2, 1, ["「오늘(이번 달) 쓸 수 있는 횟수를 다 썼습니다.", "○월 ○일부터 다시 쓸 수 있습니다」"], "warn")
    f.node("D2", 2, 2, ["「지금은 인식 기능을 쓸 수 없습니다.", "내일 다시 써 주세요」"], "warn")
    f.node("E", 3, 1, "같은 입력 화면에서 직접 입력", "alt")
    f.gap_after_col(1, 130)
    f.edge("A", "B")
    f.edge("B", "C", "통과")
    f.edge("B", "D", "개인 하루·한 달 한도를 다 씀", frm="b", to="l", seg=-1)
    f.edge("B", "D2", "운영 전체 하루 예산이 바닥남", frm="b", to="l", seg=-1)
    f.edge("D", "E")
    f.edge("D2", "E", frm="r", to="b")
    return f


def f07_01():
    f = Flow("같은 사람 명함 합치기의 사용자 행동", col_gap=50, max_w=200)
    f.node("A", 1, -1, "새 명함 저장 끝", "start")
    f.node("B", 1, 0, "같은 사람으로 보이는 명함이 있나", "decision")
    f.node("Z", 2, 0, "새 명함 상세 화면", "goal")
    f.node("C", 1, 1, ["후보 목록과 이유", "예: 휴대폰 번호가 같아요"], "screen")
    f.node("K", 3, 1, ["다시 누르면 같은 요청으로", "다시 보냄"], "alt")
    f.node("D", 1, 2, ["비교 화면: 두 명함을 칸마다 나란히", "기본은 새 명함 값, 칸마다 바꿀 수 있음", "전화번호는 둘 다 남김 (합쳐 10개가 넘으면 남길 번호 고르기)"], "screen")
    f.node("E", 2, 2, "합치기 누르기")
    f.node("F", 3, 2, "서버 응답", "decision")
    f.node("G", 4, 2, ["합친 명함 상세 화면", "고르지 않은 예전 값은 「예전 정보」 메모로", "되돌리기 버튼 (기한 안)"], "goal")
    f.node("H", 2, 3, "최신 내용으로 다시 비교하기 안내", "alt")
    f.node("I", 3, 3, "합칠 수 없다는 안내", "alt")
    f.node("Y", 3, 4, "명함 목록", "end")
    f.node("J", 4, 3, "지울 메모를 고르라는 안내", "alt")
    f.node("L", 5, 2, "되돌리기 누르기")
    f.node("M", 5, 3, ["두 명함으로 돌아감", "합친 뒤 고친 칸은 그대로라는 안내 (해당할 때만)"], "goal")
    f.node("N", 5, 1, "되돌릴 수 없다는 안내", "alt")
    f.gap_after_row(2, 50)
    f.gap_after_col(1, 50)

    def bus(b):
        return b["F"].b + 20

    f.edge("A", "B")
    f.edge("B", "Z", "없음, 후보 찾기 실패")
    f.edge("B", "C", "있음")
    f.edge("C", "Z", "따로 두기", frm="r", to="l:12", via=lambda b: [(b["Z"].x - 20, b["C"].cy), (b["Z"].x - 20, b["Z"].cy + 12)])
    f.edge("C", "D", "후보 하나 고르기")
    f.edge("D", "E")
    f.edge("E", "F")
    f.edge("F", "G", "성공")
    f.edge("F", "K", "연결 실패")
    f.edge("K", "E", frm="l", to="t")
    f.edge("F", "H", "먼저 고치거나 합침", frm="b", to="t", via=lambda b: [(b["F"].cx, bus(b)), (b["H"].cx, bus(b))], seg=-1)
    f.edge("F", "I", "한쪽이 이미\n지워지거나 합쳐짐", frm="b", to="t", ldy=34)
    f.edge("F", "J", "메모가 50개를 넘음", frm="b", to="t", via=lambda b: [(b["F"].cx, bus(b)), (b["J"].cx, bus(b))], seg=-1)
    f.edge("H", "D", frm="l", to="b")
    f.edge("I", "Y")
    f.edge("G", "L")
    f.edge("L", "M")
    f.edge("L", "N", "기한이 지남, 이미 되돌림")
    return f


def f08_01():
    f = Flow("파일 내보내기의 사용자 행동", col_gap=52, max_w=190)
    f.node("A", 0, 0, "명함 목록 위쪽 톱니바퀴 → [설정] → [파일로 내보내기]")
    f.node("B", 1, 0, "형식 고르기: 엑셀용 표(CSV) 또는 연락처(VCF)")
    f.node("C", 2, 0, ["메모 포함 여부 (기본 끔)", "켜면 메모가 함께 보인다는 안내"])
    f.node("D", 3, 0, "저장 위치 고르기 또는 다른 앱으로 보내기")
    f.node("E", 3, 1, "결과", "decision")
    f.node("F", 4, 1, "몇 장을 내보냈는지 안내", "goal")
    f.node("G2", 1, 2, ["마지막으로 불러온 목록으로 만들고", "몇 장인지와 그 사실을 함께 안내"], "warn")
    f.node("G", 2, 2, "다시 시도 안내", "alt")
    f.node("H", 3, 2, ["실패 안내", "반쯤 쓴 파일은 지움"], "alt")
    f.gap_after_row(1, 40)

    def bus(b):
        return b["E"].b + 24

    f.edge("A", "B")
    f.edge("B", "C")
    f.edge("C", "D")
    f.edge("D", "E")
    f.edge("E", "F", "성공")
    f.edge("E", "A", "저장 취소", frm="l", to="b")
    f.edge("E", "G2", "서버에 연결 못 함", frm="b", to="t", via=lambda b: [(b["E"].cx, bus(b)), (b["G2"].cx, bus(b))], seg=-1)
    f.edge("E", "G", "서버가 오류로 응답", frm="b", to="t", via=lambda b: [(b["E"].cx, bus(b)), (b["G"].cx, bus(b))], seg=-1)
    f.edge("E", "H", "쓰기 실패 (저장 공간 부족 등)", frm="b", to="t")
    return f


def f09_01():
    f = Flow("인맥 관리 알림을 처음 켜는 사용자 행동", col_gap=52, max_w=210)
    f.node("A", 0, 0, "[인맥] 탭에서 연락 알림 켜기", "start")
    f.node("B", 1, 0, "기본 기간 고르기 (기본 90일)")
    f.node("C", 2, 0, ["알림 권한 허락", "안드로이드 13 이상"])
    f.node("D", 3, 0, "통화 자동 기록도\n켤까", "decision")
    f.node("E", 3, 1, "시스템 화면: 발신자 표시 앱으로 지정할까요?", "screen")
    f.node("E2", 3, 2, ["연락처 읽기 권한 허락 여부", "거부하면 폰 연락처에 저장된 번호는 기록 안 됨"])
    f.node("F", 3, 3, "통화 자동 기록 켜짐", "screen")
    f.node("G", 4, 1, ["통화는 [연락함]으로 기록한다는 안내", "설정에서 다시 켤 수 있음"], "alt")
    f.node("H", 4, 4, "완료. 오늘부터 기간을 센다", "end")
    f.gap_after_col(3, 90)
    f.edge("A", "B")
    f.edge("B", "C")
    f.edge("C", "D")
    f.edge("D", "E", "예 (안드로이드 10 이상)")
    f.edge("D", "G", "아니오", frm="r", to="t")
    f.edge("E", "E2", "허락")
    f.edge("E", "G", "거부, 또는 다른 앱이\n이미 맡고 있어 그대로")
    f.edge("E2", "F")
    f.edge("F", "H", frm="b", to="l")
    f.edge("G", "H")
    return f


def f09_04():
    f = Flow("기간을 넘긴 사람 알림의 사용자 행동", col_gap=56, max_w=250)
    f.node("A", 0, 0, ["하루 한 번 오전 9시 무렵", "늦어지거나 그날 건너뛸 수 있음"], "main")
    f.node("B", 1, 0, "기간을 넘긴 사람", "decision")
    f.node("Z", 1, -1, "알림 없음", "alt")
    f.node("C", 2, 0, ["김OO님과 마지막 연락 뒤 92일이 지났습니다", "[연락함] [1주 뒤 다시]"], "screen", w=310)
    f.node("D", 2, 2, ["묶음 알림: 3명과 연락이 오래됐습니다", "펼치면 사람마다 알림 하나씩, 각각 [연락함] [1주 뒤 다시]"], "screen")
    f.node("G", 3, -1, ["그 사람 명함 화면", "바로 전화나 카카오톡"], "goal")
    f.node("E", 3, 0, ["오늘 날짜, 수단 기타로 기록", "앱은 열리지 않음"], "goal")
    f.node("F", 3, 1, "누른 날부터 7일 뒤가 되면 다시 알릴 수 있음", "goal")
    f.node("H", 3, 2, ["[인맥] 탭 안", "오래 연락 안 한 사람 목록"], "goal")
    f.gap_after_col(2, 110)

    def mid(b):
        return b["C"].r + 40

    f.edge("A", "B")
    f.edge("B", "Z", "없음")
    f.edge("B", "C", "한 명")
    f.edge("B", "D", "여러 명", frm="b", to="l", seg=-1)
    f.edge("C", "G", "알림 누르기", frm="r", to="l", via=lambda b: [(mid(b), b["C"].cy), (mid(b), b["G"].cy)], seg=-1)
    f.edge("C", "E", "[연락함]", frm="r", to="l", via=lambda b: [(mid(b), b["C"].cy)], seg=-1)
    f.edge("C", "F", "[1주 뒤 다시]", frm="r", to="l", via=lambda b: [(mid(b), b["C"].cy), (mid(b), b["F"].cy)], seg=-1)
    f.edge("D", "H", "묶음 알림 누르기")
    return f


def f09_06():
    f = Flow("명함 화면에서 직접 기록하는 사용자 행동", col_gap=48, max_w=200)
    f.node("A", 0, 0, "명함 화면의 [연락함]", "start")
    f.node("B", 1, 0, ["날짜 고르기", "기본 오늘, 미래 날짜는 고를 수 없음"])
    f.node("C", 2, 0, ["수단 고르기", "전화, 문자, 이메일, 카카오톡, 만남, 기타"])
    f.node("D", 3, 0, "저장")
    f.node("E", 4, 0, "명함 화면의 마지막 연락일과 연락 기록 목록이 바뀜", "goal")
    f.node("F", 5, 0, ["목록에서 직접·자동 기록은 길게 눌러 지우기", "회의·교환 기록은 회의 기록에서 고치라는 안내"], "screen")
    f.edge("A", "B")
    f.edge("B", "C")
    f.edge("C", "D")
    f.edge("D", "E")
    f.edge("E", "F")
    return f


def f10_01():
    f = Flow("공지 보내기의 사용자 행동", col_gap=48, max_w=175, row_gap=60, y0=44)
    f.node("A", 0, 0, "[인맥] 탭의 [공지]", "start")
    f.node("B", 1, 0, "받을 사람 고르기 (검색 가능)")
    f.node("C", 2, 0, "보낼 글 쓰기와 보내는 방법 고르기")
    f.node("D", 3, 0, ["다음 사람의 문자 앱 열기", "번호와 글이 채워져 있음"], "screen")
    f.node("E", 4, 0, "돌아오면 '문자를 보냈나요?'", "screen")
    f.node("F", 5, 0, "보낸 사람 체크 확인", "goal")
    f.node("G", 3, 1, "받을 사람 이름을 화면에 보여 주고 복사", "screen")
    f.node("H", 4, 1, ["카카오톡 공유 화면 열기", "받을 사람은 카카오톡에서 직접 고름"], "screen")
    f.node("I", 5, 1, "돌아와서 보낸 사람 체크", "goal")
    f.edge("A", "B")
    f.edge("B", "C")
    f.edge("C", "D", "문자")
    f.edge("D", "E")
    f.edge("E", "D", "남은 사람 있음", frm="t", to="t", via=lambda b: [(b["E"].cx, b["D"].y - 24), (b["D"].cx, b["D"].y - 24)], seg=1)
    f.edge("E", "F", "모두 끝")
    f.edge("C", "G", "카카오톡", frm="b", to="l", seg=-1)
    f.edge("G", "H")
    f.edge("H", "I")
    return f


def f11_01():
    f = Flow("회의 녹음 요약의 사용자 행동", col_gap=56, max_w=200, row_gap=64)
    f.node("A", 0, 0, "회의 화면의 [녹음 시작]", "start")
    f.node("B", 1, 0, "마이크 허락 확인")
    f.node("C", 2, 0, ["녹음 서비스 시작", "알림 표시"], "screen")
    f.node("D", 3, 0, ["[녹음 멈추고 요약 만들기]", "또는 3시간"])
    f.node("E", 4, 0, ["올리기 예약 작업", "인터넷이 되면 올림"], "screen")
    f.node("E1", 0, 1, ["① 올리기 준비", "서버가 한도 확인, 30분짜리 주소 발급"], "main")
    f.node("E2", 1, 1, ["② 저장소로 파일 보내기", "운영은 Cloud Storage"], "main")
    f.node("F", 2, 1, ["③ 완료 알림", "서버가 크기와 형식 확인, 분량 차감"], "main")
    f.node("G", 3, 1, ["글로 바꾸는 중", "faster-whisper"], "server")
    f.node("H", 4, 1, "녹음 파일 지움", "server")
    f.node("I", 0, 2, ["요약 중", "Ollama 또는 Claude"], "server")
    f.node("J", 1, 2, ["완료", "요약과 전체 글 표시"], "goal")
    f.node("K", 2, 2, "[요약을 회의 내용에 넣기]")

    def wrap1(b):
        return b["E"].b + 32

    def wrap2(b):
        return b["H"].b + 32

    f.edge("A", "B")
    f.edge("B", "C")
    f.edge("C", "D")
    f.edge("D", "E")
    f.edge("E", "E1", frm="b", to="t", via=lambda b: [(b["E"].cx, wrap1(b)), (b["E1"].cx, wrap1(b))])
    f.edge("E1", "E2")
    f.edge("E2", "F")
    f.edge("F", "G")
    f.edge("G", "H")
    f.edge("H", "I", frm="b", to="t", via=lambda b: [(b["H"].cx, wrap2(b)), (b["I"].cx, wrap2(b))])
    f.edge("I", "J")
    f.edge("J", "K")
    return f


ALL = {
    "flows/01-01": f01_01,
    "flows/02-01": f02_01,
    "flows/03-01": f03_01,
    "flows/03-04": f03_04,
    "flows/04-01": f04_01,
    "flows/05-01": f05_01,
    "flows/05-02": f05_02,
    "flows/06-01": f06_01,
    "flows/07-01": f07_01,
    "flows/08-01": f08_01,
    "flows/09-01": f09_01,
    "flows/09-04": f09_04,
    "flows/09-06": f09_06,
    "flows/10-01": f10_01,
    "flows/11-01": f11_01,
}


