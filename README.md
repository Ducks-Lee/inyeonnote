# 명함 앱 (이름 미정)

종이 명함을 찍으면 펜 메모까지 함께 등록되고, 그 사람과 한 회의를 캘린더에 짧게 남기고, 폰끼리 대면 명함을 주고받는 안드로이드 앱이다.

## 문서

| 보려는 것 | 위치 |
|---|---|
| 한 화면에서 모두 읽기 | [docs/site/index.html](docs/site/index.html) (브라우저로 열기) |
| 무엇을 왜 만드나 | [docs/plan.md](docs/plan.md) |
| 전체 구조와 흐름 | [docs/architecture.md](docs/architecture.md) |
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
| `app/` | 안드로이드 앱 (Kotlin + Jetpack Compose). 화면 코드는 `app/src/main/java/dev/namecard/app/ui/` |
| `server/src/namecard_server/api/` | 표현: HTTP 요청을 받아 검증하고 형식을 바꾼다 |
| `server/src/namecard_server/application/` | 응용: 명함 등록·조회·수정·삭제 같은 한 작업의 흐름 |
| `server/src/namecard_server/domain/` | 도메인: 명함 모델과 검증 규칙, 저장소 인터페이스. 다른 계층을 가져다 쓰지 않는다 |
| `server/src/namecard_server/infra/` | 인프라: PostgreSQL 저장소, 메모리 저장소, 마이그레이션(`infra/migrations/`) |
| `server/tests/` | 서버 테스트. 계층 의존 방향 위반도 여기서 잡는다 |
| `docs/` | 문서 |

의존 방향은 표현 → 응용 → 도메인, 인프라 → 도메인이다. 무엇을 고치려면 어디를 볼지는 [전체 구조의 안내 표](docs/architecture.md#무엇을-고치려면-어디를-보나)에 있다.

## 실행

| 하려는 일 | 명령 (프로젝트 맨 위에서) |
|---|---|
| 서버 테스트 | `cd server; uv run pytest` (시험용 데이터베이스 `namecard_test`를 씀) |
| 데이터베이스 구조 적용 | `cd server; uv run python -m namecard_server.infra.migrate` |
| 서버 띄우기 (로그인 없이 시험) | `cd server; $env:NAMECARD_ENVIRONMENT='dev'; uv run uvicorn namecard_server.main:app --reload` |
| 앱 빌드 | `cd app; .\gradlew.bat assembleDebug` |
| 폰에 설치 | `cd app; .\gradlew.bat installDebug` (폰을 USB로 연결하고 USB 디버깅, USB를 통해 설치를 켠 상태) |

## 개발 환경

- Android Studio, 안드로이드 SDK(플랫폼 37), 내장 Java
- Python 3.13, uv
- PostgreSQL 18 (윈도우 서비스 `postgresql-x64-18`, 포트 5432, 데이터베이스 `namecard`). 접속 주소는 `server/.env`의 `NAMECARD_DATABASE_URL`에 있고, 이 파일은 커밋하지 않는다.
- 시험용 폰: POCO X6 Pro 5G (안드로이드 15, NFC 카드 역할 지원)
- 프로젝트 경로는 영문으로만 둔다. 한글 경로에서 안드로이드 빌드가 실패하는 경우가 있다.
