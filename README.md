# 명함 앱 (이름 미정)

종이 명함을 찍으면 펜 메모까지 함께 등록되고, 그 사람과 한 회의를 캘린더에 짧게 남기고, 폰끼리 대면 명함을 주고받는 안드로이드 앱이다.

## 문서

| 보려는 것 | 위치 |
|---|---|
| **기능별로 고칠 코드와 읽을 문서** | [docs/README.md](docs/README.md) |
| 한 화면에서 모두 읽기 | [docs/site/index.html](docs/site/index.html) (브라우저로 열기) |
| 무엇을 왜 만드나 | [docs/plan.md](docs/plan.md) |
| 전체 구조와 흐름 | [docs/architecture.md](docs/architecture.md) |
| 사용자 행동과 시스템 흐름도 | [docs/flows.md](docs/flows.md) |
| 데이터베이스 설계 (ERD, 표 구조) | [docs/database.md](docs/database.md) |
| 디자인 패턴 비교 | [docs/learning/11-design-patterns.md](docs/learning/11-design-patterns.md) |
| 기술을 고른 이유 | [docs/decisions/](docs/decisions/README.md) |
| 공부 순서와 개념 | [docs/learning/00-start.md](docs/learning/00-start.md) |
| 처음 설계 초안 (자세한 판) | [docs/design.md](docs/design.md) |

문서를 고친 뒤 HTML을 다시 만들려면 다음을 실행한다.

```
uv run --with markdown python docs/build_html.py
```

## 폴더와 계층

| 폴더 | 역할 |
|---|---|
| `server/src/namecard_server/cards/` | 명함 모듈. ① `__init__.py` 공개 창구 ② `api.py` 표현 ③ `application.py` 응용 ④ `domain.py` 도메인(모델, 검증 규칙, 저장소 인터페이스) ⑤ `infra/` PostgreSQL·메모리 저장소 ⑥ `migrations/` 표 구조 SQL |
| `server/src/namecard_server/accounts/` | 계정 모듈: 구글 로그인 토큰 검증, 사용자·로그인 수단, 서버 로그인 토큰, 개발 환경의 시험 사용자. 명함 모듈과 같은 구조 |
| `server/src/namecard_server/shared/` | 여러 모듈이 함께 쓰는 것: 설정, 공통 오류 형식, DB 연결, 마이그레이션 실행기, 상태 확인 |
| `server/src/namecard_server/main.py` | 조립: 모듈을 만들어 끼우고 주소를 등록한다 |
| `server/tests/` | 서버 테스트. 계층 방향과 모듈 경계 위반도 여기서 잡는다 |
| `app/src/main/java/dev/namecard/app/` | 안드로이드 앱. ① `cards/` 명함(ui, domain, data) ② `calendar/` 캘린더(ui, data) ③ 맨 위의 `MainActivity.kt`(화면 이동), `NamecardApplication.kt`(조립) |
| `docs/` | 문서 |

코드는 기능 모듈로 먼저 나누고(모듈러 모놀리식), 모듈 안에서는 표현 → 응용 → 도메인, 인프라 → 도메인 방향을 지킨다. 다른 모듈은 공개 창구로만 부른다. 무엇을 고치려면 어디를 볼지는 [어디를 보나](docs/README.md)에 있다.

## 실행

| 하려는 일 | 명령 (프로젝트 맨 위에서) |
|---|---|
| 서버 테스트 | `cd server; uv run pytest` (시험용 데이터베이스 `namecard_test`를 씀) |
| 데이터베이스 구조 적용 | `cd server; uv run python -m namecard_server.shared.migrate` |
| 서버 띄우기 (로그인 없이 시험) | `cd server; $env:NAMECARD_ENVIRONMENT='dev'; uv run uvicorn namecard_server.main:app --reload` |
| 앱 빌드 | `cd app; .\gradlew.bat assembleDebug` |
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
