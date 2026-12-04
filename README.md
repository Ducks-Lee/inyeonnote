# 인연노트

종이 명함을 찍으면 펜으로 적은 메모까지 함께 등록하고, 그 사람과 한 회의와 연락을 기록해 인연을 이어 가게 돕는 안드로이드 앱이다.

- 기획, 요구사항, 앱, 서버, 문서를 혼자 만드는 개인 프로젝트다. 플레이스토어 공개를 목표로 개발하고 있다.
- 바로 보기: [시연 영상](#시연) · [앱 화면](#화면) · [기획서](docs/plan.md) · [구현 현황](docs/status.md)

## 목차

1. [프로젝트 소개](#프로젝트-소개)
2. [주요 기능](#주요-기능)
3. [화면](#화면)
4. [시연](#시연)
5. [구현 현황](#구현-현황)
6. [시스템 구조](#시스템-구조)
7. [기술 스택](#기술-스택)
8. [검증과 측정](#검증과-측정)
9. [실행](#실행)
10. [문서](#문서)
11. [코드와 문서 찾기](#코드와-문서-찾기)
12. [개발 환경](#개발-환경)

## 프로젝트 소개

기존 명함 서비스의 불편과 달라진 명함 교환 환경에서 시작했다.

**국내 1위 명함 앱을 쓰며 겪은 불편**
- 명함을 여러 장 등록하면 반영을 기다려야 한다. 직접 써 본 경험으로는 10여 년 전 이틀 안팎에서 요즘 두 시간 안팎으로 줄었다. 그래서 명함을 주고받는 자리에서 바로 상대를 확인하기 어려울 때가 있다.
- 명함에 손으로 적은 관계 메모를 읽지 못해 다시 손으로 입력해야 한다.
- 종이 명함 없이 주고받으려면 링크를 보내거나 QR 코드를 보여 줘야 한다.
- 만난 날짜와 회의 내용, 연락 기록을 명함 메모에 직접 적어야 한다.

**위챗 QR 교환의 불편**
- 중국에서는 종이 명함 대신 위챗 QR 코드로 명함을 교환한다. 하지만 서로 앱을 열고 QR을 비춰야 해서, 아주 가까운 사이가 아니면 교환하지 않는다.
- 교환이 관계 관리로 이어지지 않고 메신저 친구로만 남는다.

**달라진 환경**
- 재택·하이브리드 근무로 비대면 디지털 명함 교환 수요가 늘었다.
- 폰끼리 접촉해 데이터를 주고받기 쉬워졌다.

| 불편 | 인연노트의 해결 방법 |
|---|---|
| 여러 장을 등록하면 반영을 기다려야 한다 | 찍자마자 AI가 읽고 확인 화면을 보여 준다 |
| 손으로 적은 관계 메모를 다시 입력해야 한다 | AI가 인쇄 글자와 펜 글씨를 함께 읽고, 펜 글씨는 메모 칸에 넣는다 |
| QR 교환은 서로 앱을 열고 비춰야 해 번거롭다 | 양쪽이 앱에서 버튼을 누른 뒤, QR을 카메라로 비추는 대신 폰 뒷면을 맞대 교환한다(NFC). 앱이 없는 상대에게는 QR 코드와 웹 명함을 보여 준다 |
| 회의와 연락 기록을 메모에 직접 적어야 하고, 교환이 관계 관리로 이어지지 않는다 | 명함에서 바로 회의 기록과 캘린더 일정, 연락 기록, 관계 분류, 오래 연락 안 한 사람 알림으로 이어진다 |

## 주요 기능

기능마다 완료 정도는 [구현 현황](#구현-현황)에 있다.

| 기능 | 하는 일 |
|---|---|
| 명함 촬영 인식 | 명함을 찍거나 사진을 고르면 AI가 이름, 회사, 연락처 칸을 채우고, 펜 글씨는 메모 칸에 넣는다. 사용자가 확인하고 [저장]을 눌러야 명함이 생긴다 |
| 같은 사람 합치기 | 휴대폰 번호나 이메일이 같은 명함이 다시 들어오면 합칠지 묻고, 칸마다 남길 값을 고르게 한다. 30일 안에 되돌릴 수 있다 |
| 회의 기록과 캘린더 | 명함에서 참석자를 골라 회의를 기록한다. 녹음은 글로 바꿔 요약하고, 회의를 폰 캘린더에 일정으로 쓴다 |
| 폰끼리 명함 교환 | 폰 뒷면을 맞대 내 전자명함을 주고받는다. 앱이 없는 상대에게는 QR 코드와 웹 명함을 보여 준다. 모르는 사람과 잘못 교환되지 않게 양쪽이 동의해야 끝난다 |
| 인맥 관리 | 관계 분류로 명함을 나누고, 정한 기간 동안 연락하지 않은 사람을 알려 준다. 알림에서 바로 [연락함]이나 [1주 뒤 다시]를 고를 수 있다 |
| 내보내기 | 명함을 폰 연락처에 저장하거나 CSV, VCF 파일로 내보낸다 |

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

## 구현 현황

출시 1차에 넣을 기능은 두 가지를 빼고 모두 만들었다. 빠진 것은 운영용 음성 인식 서비스 연결(개발 때는 PC의 음성 인식 모델을 씀)과 인맥 관리 2차로 미룬 전화 자동 기록이다. 지금은 폰 확인과 측정을 마무리하는 단계이고, 서버 배포와 비공개 테스트 전이다(2026-12-03 기준).

| 기능 | 만듦 | 폰에서 확인함 | 남은 것 |
|---|---|---|---|
| 명함 촬영 인식 | 만듦 | [사진에서 고르기]로 인식하고 저장하기, 펜 글씨를 메모로 넣기 | ① [명함 촬영] 버튼(카메라) 경로 확인<br>② 실제 명함과 손글씨로 속도와 정확도 측정 |
| 같은 사람 합치기 | 만듦 | 합칠지 묻기, 칸마다 남길 값 고르기, 30일 안에 되돌리기 | 없음 |
| 회의 기록과 캘린더 | 만듦. 운영용 음성 인식 연결은 전 | ① 회의 기록과 폰 캘린더 일정 쓰기<br>② 녹음을 글로 바꾸고 요약하기 | ① 구글캘린더 웹 화면에서 확인<br>② 1시간 넘는 녹음 시험<br>③ 운영용 음성 인식 서비스를 고르고 연결 |
| 폰끼리 명함 교환 | 만듦 | NFC(폰 두 대로 역할을 바꿔 가며), QR, 웹 명함, 양쪽 동의 | 한 번 맞대 서로 주고받기를 폰 두 대로 확인 |
| 인맥 관리 | 1차 만듦 | 관계 분류로 거르기, 오래 연락 안 한 사람 목록, 직접 연락 기록 | ① 실제 알림이 뜨는지 확인<br>② 전화·문자·이메일 버튼의 연락 기록 확인<br>③ 전화 자동 기록 개발(2차) |
| 내보내기 | 만듦 | CSV, VCF 저장 위치 화면과 공유 창 | ① 내보낸 파일 열어 보기<br>② [폰 연락처에 저장] 확인 |

출시 전에 남은 일
- 위 표의 남은 폰 확인
- 실제 명함으로 속도와 정확도 측정, 합격 수치 결정
- 운영용 음성 인식 서비스를 고르고 연결
- 계정 삭제 폰 확인과 개인정보처리방침 마무리
- 서울 Cloud Run 배포와 배포 전 준비
- 남은 보안 점검
- 테스터 12명과 14일 비공개 테스트

항목별 근거와 빠진 것은 [구현 현황](docs/status.md)에 있다.

## 시스템 구조

![인연노트 전체 구성도](docs/images/architecture.svg)

- 앱은 AI 모델을 직접 부르지 않고 API 키도 갖지 않는다. 서버가 로그인과 무료 한도를 확인한 뒤 Claude를 부르고, 돌아온 값의 모양을 검증한다.
- 인식 결과는 확인 화면의 칸에 채워질 뿐이고, 사용자가 고친 뒤 저장한다.
- 녹음 파일은 서버를 거치지 않고 녹음 파일 저장소로 바로 올린다. Cloud Run이 요청 하나에 받는 크기에 한도(32MiB)가 있기 때문이다. 개발 때는 서버 디스크 폴더가 같은 역할을 한다.
- 그림의 클라우드 부분은 배포 계획이다. 개발 때는 PC에서 서버 하나와 PostgreSQL을 띄운다.

구성 요소별 역할과 흐름의 규칙은 [전체 구조](docs/architecture.md)와 [사용자 행동과 시스템 흐름](docs/flows.md)에 있다.

## 기술 스택

| 영역 | 기술 | 쓰는 곳 |
|---|---|---|
| 앱 | Kotlin, Jetpack Compose | 안드로이드 화면 |
| | ML Kit | 문서 스캐너, QR 읽기 |
| | NFC 카드 역할(HCE) | 폰끼리 명함 교환 |
| 서버 | Python 3.13, FastAPI | API, 웹 명함 페이지 |
| | PostgreSQL 18 | 모든 데이터의 원본 |
| | pytest | 자동 시험 |
| AI | Claude Haiku 5.5 | 명함 인식, 회의 요약(출시용) |
| | faster-whisper | 개발용 음성 인식 |
| | Ollama(EXAONE) | 개발용 회의 요약 |
| 배포 계획 | Google Cloud Run(서울), Cloud SQL, Cloud Storage | 서버, 데이터베이스, 녹음 파일 임시 보관 |

기술을 고른 이유는 [기술 결정 기록](docs/decisions/README.md)에 있다.

## 검증과 측정

- **자동 시험:** 서버 772개, 앱 355개가 모두 통과한다. 외부 AI와 캘린더는 가짜로 바꿔 규칙과 흐름을 확인한다. 카메라 촬영 경로는 자동 시험과 폰 확인 모두 아직이다.
- **계층 규칙 검사:** 모듈 사이 호출과 계층 방향을 어기면 서버 시험이 실패한다.
- **폰 확인:** 개발용 폰에서 직접 해 본 기능은 [구현 현황](docs/status.md)에 "폰에서 확인함"으로 따로 표시한다.
- **명함 인식 비용:** 한 장에 약 170마이크로달러(1달러 1,400원 기준 약 0.24원)다. 사진 긴 변을 1024픽셀로 줄이고, 고정 지시문을 캐시에 두어 아낀다. 근거는 [결정 기록 003](docs/decisions/003-card-recognition.md)에 있다.
- **인식 응답 시간:** 시험용 명함 5장에서 AI 응답만 잰 값은 1.8–3.2초였다. 합격 기준은 찍은 뒤 확인 화면이 뜰 때까지의 시간이 95번째 백분위로 3초 이하인 것이며, 이 전체 시간은 아직 재지 않았다.
- **운영 비용 추정:** 사용자 1,000명이면 월 약 78–363달러다. 대부분이 녹음을 글로 바꾸는 비용이고, Claude 몫은 약 4.8달러다. 계산은 [운영 비용 산정](docs/operating-cost.md)에 있다.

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

## 문서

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
- [기존 명함 앱 조사](docs/research/remember.md): 리멤버와 경쟁 앱 비교, 인연노트에 반영한 점

**개인정보**
- [개인정보 처리방침 공개용 초안](docs/privacy-policy-public-draft.md)
- [개인정보처리방침 내부 정리](docs/privacy-policy-draft.md)

**학습 자료** ([학습 안내](docs/learning/00-start.md))
- [Kotlin 기초](docs/learning/01-kotlin.md), [Jetpack Compose 화면](docs/learning/02-compose.md), [안드로이드 앱 구조와 권한](docs/learning/03-android-app.md)
- [FastAPI 서버](docs/learning/04-fastapi.md), [PostgreSQL과 동시 요청](docs/learning/05-postgresql.md), [구글 로그인과 신원 증명 확인](docs/learning/06-google-login.md)
- [Claude API로 명함 읽기](docs/learning/07-claude-api.md), [NFC 카드 역할과 읽기 역할](docs/learning/08-nfc.md), [기기 캘린더에 일정 쓰기](docs/learning/09-calendar.md)
- [계층 분리](docs/learning/10-layers.md), [디자인 패턴 비교](docs/learning/11-design-patterns.md), [보안과 개인정보](docs/learning/12-security.md)

## 코드와 문서 찾기

- 서버는 `server/`, 안드로이드 앱은 `app/`, 문서는 `docs/`에 있다.
- 코드는 기능 모듈로 먼저 나누고(모듈러 모놀리식), 모듈 안에서는 표현 → 응용 → 도메인, 인프라 → 도메인 방향을 지킨다. 다른 모듈은 공개 인터페이스로만 부른다.
- 모듈과 폴더의 역할은 [전체 구조의 코드 구조](docs/architecture.md#코드-구조)에, 작업별로 볼 코드와 문서는 [작업별 코드와 문서 위치](docs/README.md)에 있다.

## 개발 환경

- Android Studio, 안드로이드 SDK(플랫폼 37), 내장 Java
- Python 3.13, uv
- PostgreSQL 18 (윈도우 서비스 `postgresql-x64-18`, 포트 5432, 데이터베이스 `namecard`). 접속 주소는 `server/.env`의 `NAMECARD_DATABASE_URL`에 있고, 이 파일은 커밋하지 않는다.
- 시험용 폰: POCO X6 Pro 5G (안드로이드 15, NFC 카드 역할 지원)
- 프로젝트 경로는 영문으로만 둔다. 한글 경로에서 안드로이드 빌드가 실패하는 경우가 있다.
