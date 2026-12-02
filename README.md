# 인연노트

종이 명함을 찍으면 펜 메모까지 함께 등록되고, 그 사람과 한 회의를 캘린더에 짧게 남기고, 폰끼리 대면 명함을 주고받는 안드로이드 앱이다.

## 문서

모든 문서를 한 화면에서 읽으려면 [docs/site/index.html](docs/site/index.html)을 내려받아 브라우저로 연다.

**기획과 진행**
- [기획서](docs/plan.md): 무엇을 왜 만드는지, 단계별 계획
- [요구사항 정의서](docs/requirements.md): 기능·비기능 요구사항, 확인 방법, 상태
- [구현 현황](docs/status.md): 기능별 완료 정도와 출시 전 남은 일
- [운영 비용 산정](docs/operating-cost.md): 사용자 규모별 월 비용

**설계**
- [전체 구조](docs/architecture.md): 구성 요소, 코드 구조, 주요 흐름의 규칙
- [사용자 행동과 시스템 흐름](docs/flows.md): 시나리오별 흐름도
- [화면 지도](docs/screens.md): 화면과 이동 경로
- [데이터베이스 설계](docs/database.md): ERD와 표 구조
- [인맥 관리 설계안](docs/design-relationships.md): 관계 분류, 연락 기록, 알림
- [부하 시험 결과](docs/load-test.md)
- [작업별 코드와 문서 위치](docs/README.md): 기능별로 고칠 코드와 읽을 문서

**기술 결정 기록** ([목록](docs/decisions/README.md))
- [001 앱 개발 언어·프레임워크](docs/decisions/001-app-platform.md)
- [002 서버](docs/decisions/002-server.md)
- [003 명함 인식 방식](docs/decisions/003-card-recognition.md)
- [004 캘린더 연동](docs/decisions/004-calendar.md)
- [005 폰끼리 명함 교환](docs/decisions/005-contact-exchange.md)
- [006 데이터베이스](docs/decisions/006-database.md)
- [007 구글 로그인 구현 방식](docs/decisions/007-google-login.md)
- [008 코드 구조 패턴](docs/decisions/008-code-structure.md)
- [009 회의 녹음을 글로 바꾸는 방식](docs/decisions/009-speech-to-text.md)
- [010 서버를 올릴 곳](docs/decisions/010-server-hosting.md)

**조사**
- [기능 도입 전 가능성 조사](docs/research/feasibility.md)
- [기존 명함 앱 조사](docs/research/remember.md)

**개인정보**
- [개인정보 처리방침 공개용 초안](docs/privacy-policy-public-draft.md)
- [개인정보처리방침 내부 정리](docs/privacy-policy-draft.md)

**학습 자료** ([학습 안내](docs/learning/00-start.md))
- [Kotlin 기초](docs/learning/01-kotlin.md), [Jetpack Compose 화면](docs/learning/02-compose.md), [안드로이드 앱 구조와 권한](docs/learning/03-android-app.md)
- [FastAPI 서버](docs/learning/04-fastapi.md), [PostgreSQL과 동시 요청](docs/learning/05-postgresql.md), [구글 로그인과 신원 증명 확인](docs/learning/06-google-login.md)
- [Claude API로 명함 읽기](docs/learning/07-claude-api.md), [NFC 카드 역할과 읽기 역할](docs/learning/08-nfc.md), [기기 캘린더에 일정 쓰기](docs/learning/09-calendar.md)
- [계층 분리](docs/learning/10-layers.md), [디자인 패턴 비교](docs/learning/11-design-patterns.md), [보안과 개인정보](docs/learning/12-security.md)

## 화면

작성자 본인 명함을 빼면 화면 속 사람과 회사, 연락처는 지어낸 예시다.

| 명함 인식 | 명함 상세 | 같은 사람 합치기 | 회의 기록 |
|---|---|---|---|
| <img src="docs/media/01-scan-ai-fill.png" width="200" alt="명함 사진을 고르면 AI가 이름, 회사, 전화번호 칸을 채운 화면"> | <img src="docs/media/02-card-detail.png" width="200" alt="명함 상세의 메모와 전화, 문자, 이메일, 연락함 단추"> | <img src="docs/media/03-same-person-merge.png" width="200" alt="같은 사람의 두 명함에서 남길 값을 고르는 화면"> | <img src="docs/media/04-meeting-record.png" width="200" alt="참석자, 제목, 시간, 회의 내용, 요약이 있는 회의 기록"> |
| **녹음 요약** | **오래 연락 안 한 사람** | **내 전자명함 QR** | **웹 명함(브라우저)** |
| <img src="docs/media/05-recording-summary.png" width="200" alt="회의 녹음을 요약한 결과"> | <img src="docs/media/06-long-no-contact.png" width="200" alt="기준 기간을 넘긴 사람과 연락함 단추"> | <img src="docs/media/07-my-card-qr.png" width="200" alt="내 전자명함 QR과 공개할 칸 설정"> | <img src="docs/media/08-web-card.png" width="200" alt="앱이 없는 사람이 브라우저로 여는 웹 명함"> |

## 시연

전체 시연 영상(1분 39초)

https://github.com/user-attachments/assets/d625b9f0-38fd-49cc-812c-21c6f8c139d2

| 1. 명함 등록 (24초) | 2. 명함 활용 (20초) |
|---|---|
| <img src="docs/media/demo-1-register.gif" width="240" alt="명함 사진을 고르면 AI가 칸을 채우고 펜 글씨를 메모로 넣는 과정"> | <img src="docs/media/demo-2-card-use.gif" width="240" alt="명함 상세에서 메모와 연락 단추를 보고 같은 사람 명함을 합치는 과정"> |
| 사진을 고르면 AI가 칸을 채우고, 펜으로 적은 글씨는 손글씨 메모로 들어간다. | 메모와 연락 단추, 관계 분류를 보고, 회사를 옮긴 같은 사람의 예전 명함을 합친다. |
| **3. 회의 기록 (24초)** | **4. 인맥 관리 (23초)** |
| <img src="docs/media/demo-3-meeting.gif" width="240" alt="회의 기록과 녹음 요약을 보고 폰 캘린더에 일정을 쓰는 과정"> | <img src="docs/media/demo-4-relationships.gif" width="240" alt="관계 분류로 명함을 거르고 오래 연락 안 한 사람에게 연락을 기록하는 과정"> |
| 참석자와 내용, 녹음 요약을 확인하고 폰 캘린더에 일정을 쓴다. | 관계 분류로 명함을 거르고, 기준 기간을 넘긴 사람에게 연락했다고 기록한다. |

## 폴더와 계층

- 서버는 `server/`, 안드로이드 앱은 `app/`, 문서는 `docs/`에 있다.
- 코드는 기능 모듈로 먼저 나누고(모듈러 모놀리식), 모듈 안에서는 표현 → 응용 → 도메인, 인프라 → 도메인 방향을 지킨다. 다른 모듈은 공개 인터페이스로만 부른다.
- 모듈과 폴더의 역할은 [전체 구조의 코드 구조](docs/architecture.md#코드-구조)에, 작업별로 볼 코드와 문서는 [작업별 코드와 문서 위치](docs/README.md)에 있다.

## 실행

| 하려는 일 | 명령 (프로젝트 맨 위에서) |
|---|---|
| 서버 테스트 | `cd server; uv run pytest` (시험용 데이터베이스 `namecard_test`를 씀) |
| 데이터베이스 구조 적용 | `cd server; uv run python -m namecard_server.shared.migrate` |
| 서버 띄우기 (로그인 없이 시험) | `cd server; $env:NAMECARD_ENVIRONMENT='dev'; uv run uvicorn namecard_server.main:app --reload` |
| 앱 빌드 | `cd app; .\gradlew.bat assembleDebug` |
| 문서 HTML 다시 만들기 | `uv run --with markdown python docs/build_html.py` |
| 폰에 설치 | `cd app; .\gradlew.bat installDebug` (폰을 USB로 연결하고 USB 디버깅, USB를 통해 설치를 켠 상태) |
| 폰이 USB 없이 서버에 붙기 (같은 공유기) | ① `app/local.properties`에 `DEV_SERVER_HOST=PC의 집 안 네트워크 주소`(예: `192.168.0.10`, `ipconfig`의 IPv4 주소)를 넣고 앱을 다시 빌드해 설치. 안드로이드 17 이상 폰은 집 안 네트워크 접근 권한도 준다: `adb shell pm grant dev.namecard.app android.permission.ACCESS_LOCAL_NETWORK`(또는 앱 정보 > 권한)<br>② 서버를 `--host 0.0.0.0 --port 8000`으로 띄움<br>③ PC 방화벽에서 개인 네트워크의 8000번을 엶(관리자 터미널): `New-NetFirewallRule -DisplayName "Namecard dev server 8000 (Private)" -Direction Inbound -Protocol TCP -LocalPort 8000 -Profile Private -Action Allow`<br>④ PC 주소가 바뀌면 앱을 다시 빌드해야 하므로 공유기에서 PC 주소를 고정해 두면 좋다. `dev` 환경은 로그인 없이 받으므로 집 네트워크에서만 쓴다 |

### 서버 설정 값

| 설정 | 뜻 |
|---|---|
| `NAMECARD_DATABASE_URL` | PostgreSQL 접속 주소. 없으면 메모리 저장소. `production`에서는 필수 |
| `NAMECARD_ENVIRONMENT` | 실행 환경. `local`(기본), `dev`, `test`, `production` 중 하나만 받고, 다른 값이면 서버가 켜지지 않는다<br>① `dev`: 로그인 없이 개발용 시험 사용자로 명함 요청을 받는다. 그래서 DB 주소는 이 PC(`localhost`, `127.0.0.1`, `::1`)만 허용하고, DB 주소가 없으면 메모리 저장소로 켜진다. 서비스 파일(`service`)로 지정한 주소는 거부한다. 서버를 바깥 네트워크에 열거나 터널로 원격 DB에 잇는 경우는 막지 못하니 개발 PC에서만 쓴다<br>② `production`: 자동 API 문서(`/docs`, `/redoc`, `/openapi.json`)를 끈다. DB 주소, 구글 client ID, 지문 비밀 키가 없으면 서버가 켜지지 않는다 |
| `NAMECARD_GOOGLE_CLIENT_IDS` | 구글 로그인 토큰의 발급 대상으로 허용할 앱 등록 번호(쉼표로 구분). 없으면 구글 로그인 주소가 503. `production`에서는 필수 |
| `NAMECARD_SESSION_TTL_DAYS` | 서버 로그인 토큰의 유효 기간(일). 기본 30, 1–365 |
| `NAMECARD_ACCOUNT_FINGERPRINT_KEY` | 삭제 계정 최소 기록에 남기는 구글 계정 지문의 비밀 키. 32자 이상 무작위 문자열. `production`에서는 필수이고, 그 밖에서는 없으면 개발용 고정 키를 쓴다. 한 번 정하면 바꾸지 않는다 |
| `NAMECARD_ACCOUNT_DELETION_GRACE_DAYS` | 계정 삭제를 요청한 뒤 완전히 지우기까지의 유예 기간(일). 기본 30. 앱 확인 창과 개인정보처리방침이 "30일"로 적혀 있어, 바꾸면 그 문구도 함께 고친다 |
| `NAMECARD_DELETED_ACCOUNT_RETENTION_DAYS` | 삭제 계정 최소 기록의 보관 기간(일). 기본 365 |

## 개발 환경

- Android Studio, 안드로이드 SDK(플랫폼 37), 내장 Java
- Python 3.13, uv
- PostgreSQL 18 (윈도우 서비스 `postgresql-x64-18`, 포트 5432, 데이터베이스 `namecard`). 접속 주소는 `server/.env`의 `NAMECARD_DATABASE_URL`에 있고, 이 파일은 커밋하지 않는다.
- 시험용 폰: POCO X6 Pro 5G (안드로이드 15, NFC 카드 역할 지원)
- 프로젝트 경로는 영문으로만 둔다. 한글 경로에서 안드로이드 빌드가 실패하는 경우가 있다.
