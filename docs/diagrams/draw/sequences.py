"""흐름 문서의 시스템 흐름 그림(주고받는 순서 그림)."""

from kit import Sequence

APP = ("app", "인연노트", "app")
SERVER = ("server", "서버", "server")
DB = ("db", "데이터베이스", "db")
USER = ("user", "사용자", "user")


def s01_02():
    return Sequence(
        "로그인과 로그아웃의 시스템 흐름",
        [APP, SERVER, ("google", "구글", "ext"), DB],
        [
            ("msg", "app", "server", "일회용 번호 요청"),
            ("msg", "server", "db", "번호의 해시와 기한(10분) 저장"),
            ("reply", "server", "app", "일회용 번호"),
            ("self", "app", "안드로이드 기본 로그인 기능에 그 번호를 실어 구글 ID 토큰 받기 (토큰 안에 번호가 들어간다)"),
            ("msg", "app", "server", "구글 ID 토큰 보내기"),
            ("msg", "server", "google", "서명 확인용 공개 키 받기 (보관해 두고 재사용)"),
            ("self", "server", "서명, 발급자, 발급 대상(앱의 구글 등록 번호), 만료 시각 확인"),
            ("msg", "server", "db", "토큰 속 번호가 내준 것이고 기한 안이며 아직 안 쓰였는지 보고 사용 표시 (한 문장으로 처리해 동시에 와도 하나만 통과)"),
            ("msg", "server", "db", "서비스 종류(구글)와 구글 사용자 고유 번호로 사용자 찾기"),
            ("block", "조건", [("처음 온 사람", [("msg", "server", "db", "사용자 한 줄과 로그인 수단 한 줄 만들기")])]),
            ("msg", "server", "db", "로그인 토큰의 해시와 만료 시각 저장 (원문은 저장하지 않음)"),
            ("reply", "server", "app", "로그인 토큰 (기본 30일 유효)"),
            ("self", "app", "로그인 토큰을 안드로이드 키 저장소의 키로 암호화해 폰에 보관"),
            ("note", "app", "server", "이후 요청에는 로그인 토큰만 붙인다. 구글에는 다시 묻지 않는다"),
            ("msg", "app", "server", "로그아웃"),
            ("msg", "server", "db", "그 토큰을 폐기 표시 → 바로 무효"),
            ("self", "app", "폰에 보관한 토큰 사본 지우기 (서버에 닿지 못해도 지운다)"),
        ],
    )


def s01_03():
    return Sequence(
        "계정 삭제의 시스템 흐름",
        [USER, APP, SERVER, DB],
        [
            ("msg", "user", "app", "[계정 삭제] → 확인 창에서 [삭제 요청]"),
            ("self", "app", "\"삭제 진행 중\" 표시를 폰에 저장 (토큰의 지문)"),
            ("msg", "app", "server", "DELETE /me (로그인 토큰)"),
            ("msg", "server", "db", "사용자 줄 잠금 → 삭제 요청 시각 적기 (이미 있으면 그대로) → 로그인 기록 모두 지우기"),
            ("reply", "server", "app", "200 (지워질 시각)"),
            ("self", "app", "보낸 토큰이 지금 토큰이면 로그아웃"),
            ("self", "app", "표시가 있는 채로 로그아웃됨 → 폰 기록 지우기 (내보내기 임시 파일, 구글 로그인 선택 상태) → 표시 지움"),
            ("reply", "app", "user", "로그인 화면"),
            ("note", "server", "db", "30일 뒤, 1시간마다 도는 정리 작업"),
            (
                "msg",
                "server",
                "db",
                "계정마다 한 트랜잭션: 사용자 줄 잠금(FOR NO KEY UPDATE) → 요청이 아직 있는지 다시 확인 → 사용 횟수 읽기 → 인식 기록 → 명함 잠금 → 회의·참석자 → 메모·합친 기록·명함 → 처리한 요청 기록 → 사용 횟수 → 삭제 계정 최소 기록 남기기 → 로그인 기록 → 사용자",
            ),
        ],
    )


def s01_04():
    return Sequence(
        "삭제 예정 계정 되살리기의 시스템 흐름",
        [USER, APP, SERVER],
        [
            ("msg", "user", "app", "같은 구글 계정으로 로그인"),
            ("msg", "app", "server", "POST /auth/google (구글 확인증)"),
            ("reply", "server", "app", "403 account_deletion_pending (지워질 시각)"),
            ("reply", "app", "user", "\"이 계정은 ○월 ○일에 지워질 예정입니다. 되살릴까요?\" [되살리기] [취소]"),
            ("msg", "user", "app", "[되살리기]"),
            ("msg", "app", "server", "새 일회용 번호 → 구글 확인증 다시 받기 → POST /auth/google (restore: true)"),
            ("self", "server", "구글 확인증 검증 → 삭제 요청 시각 지우기 → 로그인 토큰 발급"),
            ("reply", "server", "app", "200 (로그인)"),
            ("reply", "app", "user", "명함 목록 (기록 그대로)"),
        ],
    )


def s02_02():
    return Sequence(
        "명함 촬영 인식의 시스템 흐름",
        [APP, SERVER, DB, ("ai", "AI 모델", "ext")],
        [
            ("self", "app", "긴 변 1024픽셀 JPEG로 줄이기 (사진 방향 바로 세우기)"),
            ("msg", "app", "server", "POST /cards/scans (본문에 사진 바이트 그대로)"),
            ("self", "server", "크기(4MB)와 형식 확인, 사진 해시 계산"),
            ("msg", "server", "db", "같은 사용자의 같은 사진 결과가 1시간 안에 있나"),
            (
                "block",
                "조건",
                [
                    ("있음", [("reply", "server", "app", "저장한 결과 (AI 호출, 한도 차감 없음)")]),
                    (
                        "없음",
                        [
                            ("self", "server", "사진을 긴 변 1024 JPEG로 맞추기 (읽을 수 없는 사진이면 여기서 거절)"),
                            ("msg", "server", "db", "처리 중 기록 남기기 (같은 사진이 처리 중이면 409)"),
                            ("msg", "server", "db", "사용자 한도 1 올리기 + 운영 예산에 최대 비용 예약 (6번 흐름)"),
                            ("msg", "server", "ai", "고정 지시문(캐시) + 사진, 짧은 키 JSON 형식"),
                            ("reply", "ai", "server", "칸 값, 펜 글씨, 칸 밖 글자, 사용 토큰"),
                            ("self", "server", "전화번호·이메일 모양 정리 (틀린 값은 칸 밖 글자로)"),
                            ("msg", "server", "db", "예약을 실제 비용으로 정산, 인식 기록 마치기"),
                            ("reply", "server", "app", "인식 결과 (명함으로 저장 안 함)"),
                        ],
                    ),
                ],
            ),
            ("note", "app", "app", "사용자가 확인하고 고친다"),
            ("msg", "app", "server", "저장을 누르면 명함 등록 (손글씨 메모는 source: handwriting) → 3번 흐름"),
        ],
    )


def s03_02():
    return Sequence(
        "명함 등록과 다시 보내기의 시스템 흐름",
        [APP, SERVER, DB],
        [
            ("self", "app", "요청 고유 번호 정하기 (같은 입력 화면에서 같은 내용이면 같은 번호)"),
            ("msg", "app", "server", "명함 등록 (요청 고유 번호 포함)"),
            ("self", "server", "입력 검사 (이름이나 회사 중 하나는 필수, 전화번호·이메일 모양)"),
            (
                "block",
                "조건",
                [
                    ("입력 오류", [("reply", "server", "app", "422와 틀린 칸 목록")]),
                    (
                        "통과",
                        [
                            ("msg", "server", "db", "한 묶음으로: 명함 저장 + 처리한 요청 기록"),
                            ("lost", "server", "app", "응답이 중간에 끊김"),
                            ("msg", "app", "server", "같은 번호로 다시 보내기"),
                            ("msg", "server", "db", "한 묶음으로: 명함 저장 시도 + 처리한 요청 기록 시도"),
                            ("reply", "db", "server", "같은 번호 기록이 이미 있음 → 이번 명함은 되돌림"),
                            ("reply", "server", "app", "처음 돌려준 명함을 그대로 돌려줌"),
                        ],
                    ),
                ],
            ),
        ],
    )


def s03_03():
    return Sequence(
        "명함 수정 충돌의 시스템 흐름",
        [APP, SERVER, DB],
        [
            ("msg", "app", "server", "바뀐 칸 + 수정 화면을 열 때 본 버전 번호 (예: 3)"),
            ("msg", "server", "db", "지금 버전 번호 읽기"),
            (
                "block",
                "조건",
                [
                    (
                        "다른 곳에서 먼저 고쳐 지금 버전 번호가 4",
                        [("reply", "server", "app", "409 다른 곳에서 먼저 고침"), ("msg", "app", "server", "최신 내용 다시 불러오기")],
                    ),
                    (
                        "버전 번호가 3 그대로",
                        [
                            ("msg", "server", "db", "버전 번호가 아직 3일 때만 덮어쓰기 (동시에 온 요청도 막음)"),
                            ("reply", "db", "server", "버전 번호 4로 저장"),
                            ("reply", "server", "app", "고친 명함"),
                        ],
                    ),
                ],
            ),
        ],
    )


def s03_05():
    return Sequence(
        "메모의 시스템 흐름",
        [APP, SERVER, DB],
        [
            ("msg", "app", "server", "메모 추가 (요청 고유 번호 포함)"),
            ("msg", "server", "db", "한 묶음으로: 명함이 있고 메모가 50개 미만일 때만 저장 + 처리한 요청 기록"),
            ("reply", "server", "app", "새 메모"),
            ("msg", "app", "server", "메모 수정 (메모를 불러올 때 본 메모 버전 번호)"),
            (
                "block",
                "조건",
                [
                    (
                        "메모 버전 번호가 달라짐",
                        [
                            ("reply", "server", "app", "409 다른 곳에서 이 메모를 먼저 고침"),
                            ("msg", "app", "server", "명함 다시 불러오기 (최신 메모 내용 받기)"),
                        ],
                    ),
                    (
                        "그대로",
                        [("msg", "server", "db", "버전 번호가 그대로일 때만 덮어쓰기"), ("reply", "server", "app", "고친 메모")],
                    ),
                ],
            ),
            ("msg", "app", "server", "메모 삭제"),
            ("reply", "server", "app", "204"),
        ],
    )


def s04_02():
    return Sequence(
        "회의 기록과 캘린더의 시스템 흐름",
        [APP, SERVER, DB, ("cal", "폰 캘린더", "phone")],
        [
            ("msg", "app", "server", "회의 기록 저장 (참석자, 시작·종료 시각, 시간대, 본문, 요청 고유 번호)"),
            ("msg", "server", "db", "회의 기록 원본과 참석자 저장"),
            ("reply", "server", "app", "저장됨 (회의 기록 번호)"),
            (
                "block",
                "선택",
                [
                    (
                        "캘린더에도 쓰기를 고른 경우",
                        [
                            ("msg", "app", "cal", "일정 쓰기 (기본은 제목과 참석자만)"),
                            ("reply", "cal", "app", "일정 번호"),
                            ("self", "app", "회의 기록 번호와 일정 번호를 폰 안에 함께 보관"),
                        ],
                    )
                ],
            ),
            ("note", "cal", "cal", "구글 계정 캘린더이고 동기화가 켜져 있으면 폰이 구글 캘린더로 올린다"),
        ],
    )


def s05_04():
    return Sequence(
        "명함 교환의 시스템 흐름",
        [("a", "A의 인연노트 (명함 주인)", "app"), SERVER, ("b", "B의 인연노트 (요청하는 쪽)", "app"), DB],
        [
            ("msg", "a", "server", "PUT /me/card (칸, 공개 칸)"),
            ("msg", "server", "db", "my_cards 저장 (처음이면 웹 명함 주소 값 생성)"),
            ("reply", "server", "a", "주소 값 → 앱이 QR로 그림 (NFC면 태그 흉내로 전달)"),
            (
                "note",
                "a",
                "b",
                "NFC는 한 번 맞댈 때 B의 앱이 A의 주소를 읽고, B 자신의 주소를 전용 명령으로 A의 앱에 보낸다. 두 앱이 각자 아래 미리보기와 요청을 한다",
            ),
            ("msg", "b", "server", "POST /exchanges/preview (주소 값은 본문에)"),
            ("reply", "server", "b", "A의 공개 칸만 (사진을 공개했으면 has_photo)"),
            ("msg", "b", "server", "POST /exchanges/preview/photo (공개한 사진만)"),
            ("msg", "b", "server", "POST /exchanges (주소 값, 읽은 방법)"),
            (
                "msg",
                "server",
                "db",
                "두 사람의 줄을 같은 순서로 잠금. 주소 값이 그사이 바뀌었으면 404. 10분 안에 교환을 마쳤으면 그 결과. A가 B에게 보낸 요청이 기다리면 그것을 승인, B가 보낸 요청이 기다리면 새로 함, 없으면 만듦",
            ),
            ("msg", "b", "server", "GET /exchanges/outgoing (NFC로 먼저 눌렀으면 잠시 동안 확인. 상대도 눌러 교환이 끝났으면 내 목록에 생긴 명함 번호)"),
            ("msg", "a", "server", "GET /exchanges/incoming (앱을 열 때)"),
            ("msg", "a", "server", "POST /exchanges/{id}/approve"),
            ("msg", "server", "db", "한 묶음으로: 양쪽 명함 저장 (명함 모듈) + 연락 기록 \"교환\" (인맥 관리 모듈) + 요청 승인"),
        ],
    )


def s06_02():
    return Sequence(
        "무료 한도 확인의 시스템 흐름",
        [APP, SERVER, DB, ("ai", "AI 모델", "ext")],
        [
            ("msg", "app", "server", "명함 사진 인식 요청"),
            ("msg", "server", "db", "한 트랜잭션으로 처리"),
            (
                "note",
                "db",
                "db",
                "① 개인 하루 사용량과 한 달 사용량을 각각 한도보다 작을 때만 1 올리기 ② 운영 예산을 상한 이하일 때만 이번 최대 비용만큼 예약. 하나라도 걸리면 올린 것을 되돌림",
            ),
            (
                "block",
                "조건",
                [
                    ("걸림", [("reply", "server", "app", "429 usage_limit_exceeded 또는 503 service_budget_exhausted (AI는 부르지 않음)")]),
                    (
                        "통과",
                        [
                            ("msg", "server", "ai", "인식 요청 → 2번 흐름"),
                            ("msg", "server", "db", "끝나면 예약을 실제 비용으로 정산 (사용자 탓이 아닌 실패면 한도 1 돌려주기)"),
                        ],
                    ),
                ],
            ),
        ],
    )


def s07_02():
    return Sequence(
        "명함 합치기의 시스템 흐름",
        [APP, SERVER, DB],
        [
            ("msg", "app", "server", "명함 등록 → 3번 흐름과 같은 처리"),
            ("reply", "server", "app", "새 명함"),
            ("msg", "app", "server", "이 명함의 합치기 후보 요청"),
            ("msg", "server", "db", "내 명함 안에서 휴대폰, 개인 이메일, 이름과 회사로 찾기"),
            ("reply", "server", "app", "후보와 이유 (최대 5장)"),
            ("note", "app", "app", "사용자가 후보와 칸 값을 고른다"),
            ("msg", "app", "server", "합치기 (두 명함, 두 버전 번호, 칸마다 어느 명함 값인지, 요청 고유 번호)"),
            ("msg", "server", "db", "한 묶음 시작, 같은 요청 고유 번호로 처리한 기록이 있나"),
            ("block", "조건", [("이미 처리함", [("reply", "server", "app", "처음 결과 그대로")])]),
            ("msg", "server", "db", "두 명함을 번호 순서로 잠금"),
            (
                "block",
                "조건",
                [
                    ("한쪽이 없음, 남의 명함", [("reply", "server", "app", "404")]),
                    ("내 명함을 합치려 함, 최종 메모가 50개 초과", [("reply", "server", "app", "422와 이유")]),
                    ("버전 번호가 다름 (다른 곳에서 먼저 고침)", [("reply", "server", "app", "409")]),
                    (
                        "통과",
                        [
                            ("self", "server", "고른 칸 값으로 새 명함 값을 만들고 규칙 검사"),
                            ("msg", "server", "db", "남긴 명함 칸 바꾸기(버전 번호 +1), 메모(버전 번호 +1)·인식 기록 옮기기"),
                            ("self", "server", "회의 참석자 옮기기 (회의 기록 모듈의 공개 인터페이스, 같은 묶음 안)"),
                            ("msg", "server", "db", "예전 정보 메모, 합친 기록(지운 명함 사본), 지운 명함 삭제, 처리한 요청 기록"),
                            ("reply", "server", "app", "합친 명함과 합친 기록 번호"),
                        ],
                    ),
                ],
            ),
        ],
    )


def s08_02():
    return Sequence(
        "파일 내보내기의 시스템 흐름",
        [USER, APP, SERVER, ("store", "폰의 저장 위치", "phone")],
        [
            ("msg", "user", "app", "형식과 메모 포함 여부 고르기"),
            ("msg", "app", "server", "내 명함 목록 (지금 있는 주소)"),
            ("reply", "server", "app", "명함과 메모"),
            ("self", "app", "파일 만들기 (내 명함 빼기, 메모는 고른 대로)"),
            ("msg", "app", "store", "저장은 위치 고르기 화면(ACTION_CREATE_DOCUMENT)으로 쓰기. 공유는 읽기 권한을 잠깐 주는 content 주소로 넘기기"),
            ("note", "app", "app", "공유용 임시 파일은 받는 앱이 다 읽을 시간을 두고, 다음 공유 때 읽기 권한을 거두고 지운다"),
        ],
    )


def s09_02():
    return Sequence(
        "통화 자동 기록의 시스템 흐름",
        [("call", "폰의 전화 기능", "phone"), APP, SERVER, DB],
        [
            ("msg", "call", "app", "새 통화 신호와 상대 번호 (발신자 표시 역할)"),
            ("reply", "app", "call", "통화 허용 응답 (서버를 기다리지 않고 곧바로)"),
            ("self", "app", "폰 안의 대조 목록에서 번호 찾기"),
            (
                "block",
                "조건",
                [
                    ("등록된 사람이 아님, 또는 같은 번호의 명함이 여러 장", [("self", "app", "아무것도 남기지 않음")]),
                    (
                        "등록된 사람 한 명",
                        [
                            ("self", "app", "이 통화의 요청 고유 번호와 기록 번호를 한 번만 만들어 저장"),
                            ("msg", "call", "app", "통화 끝 (끝을 알아내는 방법은 폰 실험으로 확인할 것)"),
                            ("msg", "app", "server", "연락 기록 (기록 번호, 명함 번호, 날짜, 전화, 통화 자동, 요청 고유 번호)"),
                            ("msg", "server", "db", "명함 먼저 잠그고 확인한 뒤 한 줄 저장"),
                            ("reply", "server", "app", "저장됨"),
                            ("self", "app", "알림 \"김OO님 통화 기록함 [취소]\""),
                        ],
                    ),
                ],
            ),
        ],
    )


def s09_03():
    return Sequence(
        "명함 화면 연락 버튼의 시스템 흐름",
        [USER, APP, ("other", "문자·메일·카카오톡 앱", "phone"), SERVER],
        [
            ("msg", "user", "app", "김OO 명함에서 카카오톡 버튼"),
            ("msg", "app", "other", "카카오톡 열기 (특정 대화방은 열 수 없음)"),
            (
                "block",
                "조건",
                [
                    ("열기 실패 (앱이 없음 등)", [("reply", "app", "user", "실패 안내. 기록하지 않음")]),
                    (
                        "열림",
                        [
                            ("self", "app", "김OO, 카카오톡, 누른 날짜를 폰 저장소에 기억"),
                            ("msg", "user", "other", "대화"),
                            ("msg", "user", "app", "인연노트로 돌아옴"),
                            ("msg", "app", "server", "연락 기록 (누른 날짜, 카카오톡, 앱 버튼, 요청 고유 번호)"),
                            ("reply", "server", "app", "저장됨"),
                            ("reply", "app", "user", "화면 아래 \"다른 앱에서 돌아와 연락한 것으로 기록했습니다. 연락하지 않았다면 [취소]\""),
                        ],
                    ),
                ],
            ),
        ],
    )


def s09_05():
    return Sequence(
        "하루 한 번 검사의 시스템 흐름",
        [("job", "폰의 예약 작업", "phone"), APP, SERVER, DB],
        [
            ("msg", "job", "app", "하루 한 번 깨움"),
            (
                "block",
                "선택",
                [
                    (
                        "인터넷이 있음",
                        [
                            ("msg", "app", "server", "알림 계산 자료 받기"),
                            ("msg", "server", "db", "명함마다 오늘까지의 마지막 연락일, 설정 읽기"),
                            ("reply", "server", "app", "계산 자료 (명함 번호, 이름, 마지막 연락일, 등록일, 기간, 끔, 쉼, 기본 설정)"),
                            ("self", "app", "폰에 저장 (받은 시각 함께)"),
                        ],
                    )
                ],
            ),
            ("self", "app", "폰 안에서 대상 계산 (아직 못 보낸 기록, 쉼, 끔도 반영)"),
            (
                "block",
                "조건",
                [
                    ("자료를 받은 지 7일이 넘음", [("self", "app", "알림 쉼. 앱을 열거나 연결되면 다시 받음")]),
                    ("대상이 있음", [("self", "app", "오늘 아직 알리지 않았으면 알림 띄우기")]),
                ],
            ),
        ],
    )


ALL = {
    "flows/01-02": s01_02,
    "flows/01-03": s01_03,
    "flows/01-04": s01_04,
    "flows/02-02": s02_02,
    "flows/03-02": s03_02,
    "flows/03-03": s03_03,
    "flows/03-05": s03_05,
    "flows/04-02": s04_02,
    "flows/05-04": s05_04,
    "flows/06-02": s06_02,
    "flows/07-02": s07_02,
    "flows/08-02": s08_02,
    "flows/09-02": s09_02,
    "flows/09-03": s09_03,
    "flows/09-05": s09_05,
}
