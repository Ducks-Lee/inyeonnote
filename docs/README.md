# 작업별 코드와 문서 위치

기능 모듈마다 고칠 코드와 읽을 문서를 모았다. 코드 구조의 원칙은 [결정 기록 008](decisions/008-code-structure.md)을 본다.

경로 줄임말:
- 서버 = `server/src/namecard_server/`
- 앱 = `app/src/main/java/dev/namecard/app/`
- 서버 테스트 = `server/tests/`

## 모듈별 안내

### 명함 (구현됨)

| 볼 것 | 위치 |
|---|---|
| 서버 코드 | ① 서버 `cards/` (공개 인터페이스 `__init__.py`)<br>② 표현 `api.py`, 응용 `application.py`, 도메인 `domain.py`, 인프라 `infra/`<br>③ 촬영 인식: 응용 `ScanService`, Claude API 호출과 프롬프트 `infra/claude.py`, 인식 기록 저장소 `infra/scan_store.py`, 설정 `infra/settings.py`<br>④ 명함 사진: 주소 `api.py`(`/cards/{id}/photo`), 응용 `CardService`의 사진 함수와 합치기용 `_PhotoLinks`, 도메인 `domain.py`(`CardPhotoStore` 인터페이스), 인프라 `infra/photos.py`(메모리·PostgreSQL 저장소, 사진 다시 만들기). 사진 다시 만들기는 `shared/photo.py`를 교환 모듈과 함께 쓴다<br>⑤ 표 구조 `cards/migrations/` |
| 앱 코드 | ① 앱 `cards/` (`ui/`, `domain/`, `data/`)<br>② 촬영 인식: 도메인 `domain/CardScan.kt`(사진 크기, 결과 채우기 규칙), 데이터 `data/AndroidScanImageReader.kt`(사진 줄이기)와 `data/ApiCardRepository.kt`(`scan`), 화면 `ui/CardScanUi.kt`(문서 스캐너, 읽는 중 표시)<br>③ 파일 내보내기: `domain/CardExport.kt`, `data/ExportFileStore.kt`, `ui/CardExportUi.kt`<br>④ 같은 사람 명함 합치기: 도메인 `domain/CardMerge.kt`(칸 선택 규칙), 화면 `ui/CardMergeScreens.kt`, `ui/CardMergeViewModel.kt`<br>⑤ 폰 연락처에 저장, 다른 앱에서 받은 글을 메모로, 메모 공유: 도메인 `domain/CardShare.kt`, 화면 `ui/ContactInsert.kt`, `ui/ShareToCardScreen.kt`<br>⑥ 명함 사진: 데이터 `data/CardPhotoCache.kt`(메모리에만 두는 사진), 화면 `ui/CardPhotoUi.kt`<br>⑦ 사진 줄이기는 공용 `shared/SquarePhoto.kt`, `shared/PhotoRules.kt`(교환과 함께 씀) |
| DB 표 | ① [cards](database.md#cards-명함-구현됨), [card_notes](database.md#card_notes-명함-메모-구현됨), [processed_requests](database.md#processed_requests-처리한-요청-구현됨), [card_merges](database.md#card_merges-명함-합친-기록-구현됨), [card_scans](database.md#card_scans-촬영-인식-기록-구현됨) |
| 흐름도 | ① [2. 명함 촬영 등록](flows.md#2-명함-촬영-등록), [3. 직접 입력 등록, 수정, 삭제](flows.md#3-직접-입력-등록-수정-삭제)<br>② [7. 같은 사람 명함 합치기](flows.md#7-같은-사람-명함-합치기)(서버와 앱 구현됨)<br>③ [8. 파일 내보내기](flows.md#8-파일-내보내기)(앱 구현됨) |
| 결정 기록 | [003 명함 인식](decisions/003-card-recognition.md)(측정 수치와 요금 줄인 방법) |
| 학습 문서 | [04 FastAPI](learning/04-fastapi.md), [05 PostgreSQL](learning/05-postgresql.md), [02 Compose](learning/02-compose.md), [07 Claude API](learning/07-claude-api.md) |
| 테스트 | ① 서버 `test_card_rules.py`, `test_card_merge_rules.py`, `test_card_service.py`, `test_cards_api.py`, `test_repository_contract.py`<br>② 서버 촬영 인식 `test_scan_rules.py`, `test_scan_service.py`, `test_scans_api.py`, `test_claude_recognizer.py`(실제 API를 부르지 않음)<br>③ 서버 명함 사진 `test_card_photos.py`(교환 복사본과 지우기 규칙, 합치기·되돌리기 포함)<br>④ 앱 `app/src/test/.../cards/` |

### 회의 기록과 캘린더 (구현됨)

| 볼 것 | 위치 |
|---|---|
| 서버 코드 | ① 서버 `meetings/` (공개 인터페이스 `__init__.py`)<br>② 표현 `api.py`, 응용 `application.py`, 도메인 `domain.py`, 인프라 `infra/`<br>③ 표 구조 `meetings/migrations/`<br>④ 명함을 지우거나 합칠 때 참석자 줄 처리: 명함 모듈이 `cards/domain.py`의 `CardLinks` 인터페이스로 부르고, `main.py`가 회의 기록 서비스를 붙인다 |
| 앱 코드 | ① 앱 `meetings/`: 표현 `ui/`(회의 목록, 쓰기·고치기, 명함 화면의 "이 사람과 한 회의"), 도메인 `domain/`(입력 규칙, 캘린더에 쓸 내용), 데이터 `data/`(서버 회의 주소, 기기 캘린더, 일정 번호 폰 안 보관)<br>② 기기 캘린더 읽기·쓰기: 앱 `calendar/data/DeviceCalendar.kt` |
| DB 표 | ① [meetings](database.md#meetings-회의-기록-구현됨), [meeting_attendees](database.md#meeting_attendees-회의-참석자-구현됨) |
| 흐름도 | [4. 회의 기록과 캘린더](flows.md#4-회의-기록과-캘린더) |
| 결정 기록 | [004 캘린더 연동](decisions/004-calendar.md) |
| 학습 문서 | [09 캘린더](learning/09-calendar.md) |
| 테스트 | ① 서버 `test_meeting_rules.py`, `test_meetings.py`<br>② 앱 `app/src/test/.../meetings/` |

### 회의 녹음 요약 (로컬 모델로 1차 구현됨)

| 볼 것 | 위치 |
|---|---|
| 서버 코드 | ① 서버 `recordings/` (공개 인터페이스 `__init__.py`)<br>② 표현 `api.py`(`/meetings/{회의 번호}/recording` 주소, 올리기 준비 `…/recording/upload`와 완료 알림 `…/recording/complete`, 개발용 올리기 주소 `PUT /recording-uploads`), 응용 `application.py`(올리기 준비와 완료, 뒤에서 글로 바꾸기와 요약), 도메인 `domain.py`(상태, 분 계산, 긴 글 나누기, 저장소 파일 이름과 형식 확인, 부품 인터페이스)<br>③ 인프라 `infra/`: 음성 인식 `whisper.py`(faster-whisper), 요약 `ollama.py`(Ollama, 개발용)·`claude.py`(Claude Haiku 5.5, 운영용), 앱이 녹음을 직접 올리는 저장소 `uploads_gcs.py`(Cloud Storage, 운영용)·`uploads_local.py`(서버 디스크, 개발용), 처리 중 녹음 파일 임시 보관 `files.py`, 작업 실행기 `jobs.py`, 저장소 `memory.py`·`postgres.py`, 설정 `settings.py`<br>④ 표 구조 `recordings/migrations/0015_meeting_recordings.sql`<br>⑤ 회의 확인은 회의 기록 서비스의 `title_of`, 회의를 지울 때는 `add_delete_listener`로 붙인 함수가 녹음 기록을 지운다. 녹음 분량 한도는 사용량 모듈 |
| 앱 코드 | ① 앱 `recordings/`: 도메인 `domain/`(상태, 저장소 인터페이스, 요약 넣기 규칙), 데이터 `data/`(서버 주소, 녹음 서비스, 올리기 예약 작업), 표현 `ui/`(회의 화면의 녹음 칸) |
| 설정 | 서버 `.env`의 `NAMECARD_SPEECH_PROVIDER`, `NAMECARD_SUMMARY_PROVIDER`, `NAMECARD_OLLAMA_URL`, `NAMECARD_OLLAMA_MODEL`, `NAMECARD_SPEECH_MONTHLY_MINUTES`, 녹음 저장소 `NAMECARD_RECORDING_STORAGE`(local 또는 gcs)·`NAMECARD_RECORDING_BUCKET`·`NAMECARD_RECORDING_SIGNER_EMAIL` 등(설명은 `recordings/infra/settings.py`, 운영 설정은 [서버 호스팅 결정](decisions/010-server-hosting.md#배포-전에-고칠-것)) |
| 실제 모델 확인 | 서버 `scripts/try_recording.py` |
| DB 표 | [meeting_recordings](database.md#meeting_recordings-회의-녹음-처리-기록-구현됨) |
| 흐름도 | [회의 녹음 요약](flows.md#회의-녹음-요약) |
| 결정 기록 | [009 음성을 글로 바꾸기](decisions/009-speech-to-text.md) |
| 테스트 | ① 서버 `test_recordings.py`(가짜 음성 인식기·요약기, 메모리와 PostgreSQL)<br>② 앱 `app/src/test/.../recordings/` |

### 공지 (앱만 구현됨)

| 볼 것 | 위치 |
|---|---|
| 앱 코드 | 앱 `notices/`: 도메인 `domain/Notice.kt`(받을 사람, 확인 규칙, 보내는 중 진행 상태), 표현 `ui/NoticeScreens.kt`, `ui/NoticeViewModel.kt` |
| 서버 | 공지 자체는 서버에 없다. 앱이 문자 앱과 카카오톡 공유 화면을 열어 준다. 보냈다고 체크한 사람은 [끝내기]를 누를 때 인맥 관리의 연락 기록(수단 "공지")으로 남긴다 |
| 기획 | [기획서 "조사한 뒤 정한 것"](plan.md#조사한-뒤-정한-것), [기능 가능성 조사](research/feasibility.md) |
| 테스트 | 앱 `app/src/test/.../notices/` |

### 교환 (구현됨, 폰 두 대로 확인함)

| 볼 것 | 위치 |
|---|---|
| 서버 코드 | ① 서버 `exchanges/` (공개 인터페이스 `__init__.py`)<br>② 표현 `api.py`(`/me/card`, `/exchanges` 주소와 로그인 없이 열리는 웹 명함 `/c/{주소 값}`), 응용 `application.py`(교환 흐름, 승인 트랜잭션), 도메인 `domain.py`(공개 칸 규칙, 사진 종류·크기 확인, 요청 상태와 기한, 연락처 파일), 인프라 `infra/`(메모리·PostgreSQL 저장소, `photo.py` 사진 다시 만들기)<br>③ 표 구조 `exchanges/migrations/0014_exchanges.sql`, `0017_my_card_photos.sql`(내 전자명함 사진). 연락 기록에 수단 "교환"을 더하는 변경은 표를 담당하는 인맥 관리 모듈의 `relations/migrations/0016_contact_log_exchange.sql`<br>④ 승인하면 명함 모듈의 공개 인터페이스(`check_fields`, `register`)로 양쪽 명함 목록에 저장하고, 공개한 사진은 `attach_received_photo`로 복사하며(보낸 사람이 사진을 지우거나 바꾸거나 비공개로 돌리거나 계정을 지우면 `forget_photos_from`으로 지움), 인맥 관리 모듈의 공개 인터페이스(`record_exchange`)로 연락 기록을 남긴다. `main.py`가 조립하고 계정 삭제 목록과 주기 정리에 붙인다 |
| 앱 코드 | ① 앱 `exchange/`: 도메인 `domain/Exchange.kt`(내 전자명함, 공개 칸, 저장소 인터페이스), 사진 자르기·줄이기는 공용 `shared/PhotoRules.kt`, `shared/SquarePhoto.kt`(명함 사진과 함께 씀), `domain/WebCardLink.kt`(웹 명함 주소 만들기·읽기, 다른 사이트 주소 거르기), `domain/NfcTag.kt`(NFC 태그 흉내와 읽기의 바이트 규칙)<br>② 데이터 `data/ApiExchangeRepository.kt`(서버 주소), `data/PhotoImages.kt`(공용 사진 줄이기를 부르고 오류를 교환 오류로 바꿈), `data/NfcExchange.kt`(NFC 태그 흉내 서비스, 읽기 모드), `data/QrCodes.kt`(QR 그리기, 구글 코드 스캐너)<br>③ 표현 `ui/ExchangeScreens.kt`(명함 목록 위 교환 줄, 내 명함, 미리보기, 받은 교환 요청, NFC로 받기), 상태 `ui/ExchangeViewModels.kt`<br>④ NFC 설정 `res/xml/apdu_service.xml`, `AndroidManifest.xml`의 서비스 |
| DB 표 | [my_cards](database.md#my_cards-내-전자명함-구현됨), [my_card_photos](database.md#my_card_photos-내-전자명함-사진-구현됨), [exchange_requests](database.md#exchange_requests-교환-요청-구현됨) |
| 흐름도 | [5. QR·링크 교환과 NFC 교환](flows.md#5-qr링크-교환과-nfc-교환) |
| 결정 기록 | [005 폰끼리 명함 교환](decisions/005-contact-exchange.md) |
| 학습 문서 | [08 NFC](learning/08-nfc.md) |
| 테스트 | ① 서버 `test_exchanges.py`(메모리·PostgreSQL, 공개하지 않은 칸과 비공개 사진이 응답에 나가지 않는지 포함)<br>② 앱 `app/src/test/.../exchange/` |
| 폰 두 대 NFC 시험 도우미 | `scripts/phone/nfc_lib.sh` (화면 글자로 버튼 누르기, 도착 화면 확인, 태그 창 세기. 지켜야 할 순서는 파일 첫머리) |

### 인맥 관리 (1차 구현됨)

| 볼 것 | 위치 |
|---|---|
| 서버 코드 | ① 서버 `relations/` (공개 인터페이스 `__init__.py`)<br>② 표현 `api.py`(`/relations` 주소), 응용 `application.py`, 도메인 `domain.py`(기록, 입력 규칙, 명함별 연락 숫자), 인프라 `infra/`(메모리·PostgreSQL 저장소)<br>③ 표 구조 `relations/migrations/0013_relations.sql`, `0016_contact_log_exchange.sql`(수단 "교환" 추가)<br>④ 명함을 합치거나 지울 때, 계정을 지울 때: 명함 모듈이 `cards/domain.py`의 `CardLinks` 인터페이스로 부른다. `main.py`가 `attach_links(relation_service, "relations")`로 붙인다<br>⑤ 회의 날짜는 회의 기록 서비스의 `list_mine`으로 읽는다 |
| 앱 코드 | ① 앱 `relations/`: 도메인 `domain/Relation.kt`(기록, 저장소 인터페이스), `domain/RelationRules.kt`(알림 대상 계산, 분류 규칙)<br>② 데이터 `data/ApiRelationRepository.kt`(서버 주소), `data/ReminderScheduler.kt`(하루 한 번 검사 예약, 알림 시각), `data/ReminderWorker.kt`(검사와 알림, 알림 버튼 처리), `data/RelationNoticeBridge.kt`(공지와의 연결)<br>③ 표현 `ui/CardRelationSection.kt`(명함 화면 칸), `ui/RelationScreens.kt`(인맥 관리 설정, 오래 연락 안 한 사람, 명함 목록 분류 거르기), 상태 `ui/*ViewModel*.kt`<br>④ 공지 받을 사람을 분류로 고르기: 앱 `notices/domain/Notice.kt`의 `NoticeRelations` 인터페이스 |
| DB 표 | [relation_preferences](database.md#relation_preferences-인맥-관리-기본-설정-구현됨), [relation_groups](database.md#relation_groups-관계-분류-구현됨), [card_relations](database.md#card_relations-명함과-분류의-연결-구현됨), [contact_logs](database.md#contact_logs-연락-기록-구현됨), [relation_settings](database.md#relation_settings-사람별-알림-설정-구현됨) |
| 흐름도 | [9. 인맥 관리 알림](flows.md#9-인맥-관리-알림) |
| 기획 | ① [핵심 기능 6번](plan.md#핵심-기능)<br>② [인맥 관리 설계안](design-relationships.md)(결정과 1·2·3차 순서) |
| 테스트 | ① 서버 `test_relations.py`(메모리·PostgreSQL), 계정 삭제 `test_account_deletion.py`<br>② 앱 `app/src/test/.../relations/`, `notices/ui/NoticeGroupPickTest.kt` |
| 2차 | 통화 자동 기록(발신자 표시 역할)과 전화가 올 때 명함 표시는 앱 `relations/data/`에 더한다 |

### 계정 (구현됨)

| 볼 것 | 위치 |
|---|---|
| 서버 코드 | ① 서버 `accounts/` (공개 인터페이스 `__init__.py`)<br>② 표현 `api.py`, 응용 `application.py`, 도메인 `domain.py`, 인프라 `infra/`(구글 토큰 검증기, 저장소, 설정)<br>③ 표 구조 `accounts/migrations/` |
| 앱 코드 | ① 앱 `accounts/`: 표현 `ui/`(로그인 화면, 계정 화면), 도메인 `domain/`(로그인 상태와 순서), 데이터 `data/`(서버 계정 주소, 구글 로그인 연동, 키 저장소 암호화 보관)<br>② 로그인 토큰을 모든 요청에 붙이는 공통 클라이언트: 앱 `shared/ApiClient.kt`<br>③ 웹 클라이언트 ID: `app/local.properties`의 `GOOGLE_WEB_CLIENT_ID`를 `app/build.gradle.kts`가 읽는다 |
| DB 표 | [users](database.md#users-사용자-구현됨), [login_identities](database.md#login_identities-로그인-수단-구현됨), [login_sessions](database.md#login_sessions-서버-로그인-기록-구현됨), [login_nonces](database.md#login_nonces-구글-로그인-일회용-번호-구현됨) |
| 흐름도 | [1. 처음 설치와 로그인](flows.md#1-처음-설치와-로그인) |
| 결정 기록 | [007 구글 로그인](decisions/007-google-login.md) |
| 학습 문서 | [06 구글 로그인](learning/06-google-login.md) |
| 계정 삭제 | ① 서버: 삭제 요청은 계정 모듈이 시각만 적고 로그인을 끊는다. 30일 뒤 1시간마다 도는 정리 작업(`main.py`의 정리 단계)이 각 모듈의 사용자 기록 삭제 함수를 차례로 부르고 최소 기록을 `deleted_accounts`에 남긴다<br>② 앱: 계정 화면의 [계정 삭제], 지운 뒤 폰 기록 지우기는 `NamecardApplication.kt`<br>③ 웹: 서버 `accounts/api.py`(표현 계층)의 `/account/delete` 페이지. 구글 로그인으로 본인을 확인하고 앱과 같은 규칙으로 요청한다<br>④ 흐름: [계정 삭제](flows.md#시스템-흐름-계정-삭제) |
| 개인정보처리방침 | ① 사실 정리: [내부 초안](privacy-policy-draft.md)<br>② 사용자에게 보일 문안: [공개용 초안](privacy-policy-public-draft.md)<br>둘 다 법적 검토 전 |
| 테스트 | ① 서버 `test_account_service.py`, `test_account_repository_contract.py`, `test_google_verifier.py`, `test_accounts_api.py`, `test_account_deletion.py`<br>② 앱 `app/src/test/.../accounts/`, `app/src/test/.../shared/ApiClientTest.kt` |

### 사용량 한도 (구현됨)

| 볼 것 | 위치 |
|---|---|
| 서버 코드 | ① 서버 `usage/` (공개 인터페이스 `__init__.py`). 지금은 촬영 인식만 쓴다<br>② 표현 `api.py`(한도 초과 오류 형식), 응용 `application.py`(한도와 예산 잡기·정산), 도메인 `domain.py`(한국 시간 날짜, 다시 쓸 수 있는 날), 인프라 `infra/`(저장소, 설정)<br>③ 표 구조 `usage/migrations/` |
| 설정 | 서버 `.env`의 `NAMECARD_SCAN_DAILY_LIMIT`, `NAMECARD_SCAN_MONTHLY_LIMIT`, `NAMECARD_DAILY_BUDGET_USD` |
| DB 표 | [usage_counters](database.md#usage_counters-사용자별-사용량-구현됨), [daily_budget](database.md#daily_budget-운영-전체-하루-예산-구현됨) |
| 흐름도 | [6. 무료 한도 초과](flows.md#6-무료-한도-초과) |
| 학습 문서 | [07 Claude API](learning/07-claude-api.md) |
| 테스트 | 서버 `test_usage_rules.py`, `test_scan_service.py`(한도·예산을 메모리와 PostgreSQL 두 저장소로 확인) |

### 공통 (구현됨)

| 볼 것 | 위치 |
|---|---|
| 서버 코드 | 서버 `shared/`: 설정, 공통 오류 형식, DB 연결, 마이그레이션 실행기, 상태 확인, 처리한 요청 기록 비우기·정리(`processed_requests.py`), 앱 링크 확인 파일(`app_links.py`), 사진 다시 만들기(`photo.py`), 모든 요청 앞의 요청 횟수 제한(`rate_limit.py`), 접속 기록 속 웹 명함 주소 가리기(`log_privacy.py`) |
| 앱 코드 | ① 앱 `shared/`: 서버 통신 클라이언트(`ApiClient.kt`, 로그인 토큰 붙이기와 401 처리)<br>② 앱 `shared/ui/`: 공통 화면 모양. 앱 전체 테마(`NamecardTheme.kt`: 색, 모서리, 글자), 노란 주 버튼(`Button.kt`, 화면은 material3 대신 이 `Button`을 import), 이름 첫 글자 동그라미(`Avatar.kt`), 아래 탭 아이콘(`TabIcons.kt`) |
| 조립 | ① 서버 `main.py`(1시간마다 오래된 기록을 지우는 정리 작업, 10분마다 인식 결과를 비우는 작업 포함)<br>② 앱 `MainActivity.kt`(로그인 여부에 따른 첫 화면, 화면 이동), `NamecardApplication.kt`(조립) |
| DB 표 | [schema_migrations](database.md#schema_migrations-적용한-구조-변경-기록-구현됨-관리용) |
| 테스트 | 서버 `test_layers.py`(계층·모듈 경계 검사), `test_cleanup.py`(주기 정리), `test_migration_files.py`, `test_health.py`, `test_routing_doc.py`(이 문서에 모든 모듈이 있는지) |

## 하려는 일별 안내

| 하려는 일 | 고칠 곳 |
|---|---|
| 명함 항목 검증 규칙 변경 | 서버 `cards/domain.py` |
| 명함 API 주소 추가 | 서버 `cards/api.py` + `cards/application.py` |
| 새 기능 모듈 추가 | ① 서버에 새 모듈 폴더, `main.py`에서 조립<br>② 앱에 새 기능 패키지<br>③ 이 문서에 모듈 절 추가(빠지면 테스트가 실패한다) |
| 여러 모듈이 함께 쓰는 설정, 오류 형식, DB 연결 | 서버 `shared/` |
| 데이터베이스 표 변경 | `<모듈>/migrations/`에 번호 붙은 SQL 파일 추가. 번호는 모든 모듈을 통틀어 겹치지 않게 한다. [DB 설계](database.md)도 함께 고친다 |
| AI 모델이나 프롬프트 변경 | 해당 모듈의 `infra/` (명함 인식은 서버 `cards/infra/claude.py`, 모델과 사진 크기 기본값은 `cards/infra/settings.py`) |
| 사용량 한도와 예산 변경 | 서버 `usage/` (기본값은 `usage/infra/settings.py`) |
| 화면 모양 변경 | 앱 `<기능>/ui/` |
| 모든 서버 요청에 붙는 헤더, 로그인 만료 처리 | 앱 `shared/ApiClient.kt` |
| NFC, 카메라, 캘린더 동작 변경 | 앱 `<기능>/data/` (기기 캘린더는 `calendar/data/`, NFC 명함 교환은 `exchange/data/NfcExchange.kt`) |
| 웹 명함 페이지 모양과 공개 규칙 | 서버 `exchanges/api.py`(페이지), `exchanges/domain.py`(공개 칸) |
| 명함 목록 검색 규칙 변경 | 앱 `cards/domain/Card.kt`(`matches`). 지금은 폰 안에서 거르고 서버 검색 주소는 없다 |
| 오래된 기록 정리 주기와 대상 | 서버 `main.py`(`cleanup_steps`) |
| 회의 기록을 다른 앱으로 보낼 글 모양 | 앱 `meetings/domain/MeetingShare.kt` |
| 글을 다른 앱으로 보내는 공유 창 | 앱 `shared/ShareText.kt` |
| 회의 기록 입력 규칙 변경 | 서버 `meetings/domain.py`와 앱 `meetings/domain/Meeting.kt`(둘 다 고친다) |
| 사용자 기록을 담는 새 표 추가 | 그 모듈 저장소의 `erase_owner`(계정 삭제 때 지우기)도 함께 고친다. 빠지면 서버 `test_account_deletion.py`가 실패한다 |
| 앱 색, 글자 모양, 모서리 둥글기 바꾸기 | 앱 `shared/ui/NamecardTheme.kt` 한 곳. 각 화면은 색을 직접 쓰지 않고 테마 색을 쓴다(QR 그림만 읽히도록 흰 바탕 검은 점으로 고정) |
| 화면 구성이나 탭 바꾸기 | 앱 `MainActivity.kt`(탭과 화면 이동 조립)와 [화면 지도](screens.md) |
| 흐름도, 구조·상태 그림, 요구사항 그림 고치기 | ① 초안 `docs/diagrams/<폴더>/*.mmd`(mermaid 글)에서 흐름과 글을 맞춘다. 흐름도는 `flows/`, 계층 구조와 상태 변화는 `overview/`, 요구사항 그림은 `requirements/`. `uv run --with markdown python docs/render_diagrams.py`로 임시 폴더에 미리보기를 그려 본다<br>② 문서 그림은 `docs/diagrams/draw/`의 그리기 코드로 만든다. 공용 부품은 `kit.py`(상자, 화살표, 주고받는 순서 그림)와 `flowkit.py`(흐름도 칸 배치), 그림별 내용은 `sequences.py`, `flowcharts.py`, `others.py`<br>③ `uv run --with pillow python docs/diagrams/draw/build.py`로 `docs/images/<같은 폴더>/*.svg`를 다시 만든다. 그림 하나만 만들 때는 `flows/03-03`처럼 이름을 붙이고, `--png <폴더>`를 붙이면 PNG로도 찍는다 |
| 그림 모양 규칙 | 그림 폭은 1,400픽셀 안팎, 상자 폭은 글자에 맞춘다. 그림 안에 제목과 한 줄 설명을 넣지 않는다(문서 제목과 겹친다). 범례와 번호별 조건은 둔다 |
| 저장소 첫 화면의 앱 화면과 시연 영상 바꾸기 | 화면 사진, 시연 GIF, 전체 시연 영상은 `docs/media/`에 두고 저장소 첫 화면 `README.md`의 "화면", "시연" 절에서 부른다. 사진과 영상에는 지어낸 예시 데이터만 나오게 하고, 개인 사진, 알림, 실제 계정 이름이 보이는 장면은 넣지 않는다 |
| 손으로 그린 그림 고치기 | 다음 SVG는 그리기 코드 없이 직접 고친다: `docs/images/architecture.svg`(전체 구성도), `docs/images/user-journey.svg`(사용자 여정), `docs/images/flows/05-03.svg`(NFC 교환), `docs/images/overview/exchange-states.svg`(교환 요청 상태), `docs/images/requirements/01-system-scope.svg`(시스템 범위도) |

## 문서 전체 목록

| 문서 | 내용 |
|---|---|
| [기획](plan.md) | 무엇을 왜 만드나, 단계별 계획 |
| [요구사항 정의서](requirements.md) | 기능·비기능 요구사항, 우선순위, 확인 방법, 상태, 추적표. 그림 초안은 `docs/diagrams/requirements/` |
| [구현 현황](status.md) | 기획서 항목별로 무엇을 만들었고 무엇이 남았나 |
| [부하 시험 결과](load-test.md) | 로컬 부하 시험 방법(`server/scripts/load_test.py`)과 결과 |
| [운영 비용 산정](operating-cost.md) | 사용자 규모별 월 운영 비용, 단가와 가정, 비용을 줄일 순서 |
| [전체 구조](architecture.md) | 구성 요소, 코드 구조, 보안 |
| [흐름도](flows.md) | 사용자 행동과 시스템 흐름 |
| [화면 지도](screens.md) | 아래쪽 탭 4개와 각 탭 안의 화면, 화면 이동 규칙 |
| [DB 설계](database.md) | ERD, 표별 구조, 담당 모듈 |
| [인맥 관리 설계안](design-relationships.md) | 관계 분류, 연락 기록, 알림, 통계의 선택지와 결정, 나눠 만드는 순서 |
| [기술 결정](decisions/README.md) | 기술을 고른 이유 |
| [학습 시작](learning/00-start.md) | 공부 순서와 개념 |
| [개인정보처리방침 초안](privacy-policy-draft.md) | 수집 항목, 외부 전송, 보관 기간, 삭제 방법 (법적 검토 전) |
| [개인정보처리방침 공개용 초안](privacy-policy-public-draft.md) | 사용자에게 보일 문안 (법적 검토 전) |
| [기존 명함 앱 조사](research/remember.md) | 리멤버와 경쟁 앱을 네 가지 기준으로 비교, 인연노트에 반영한 점 |
| [기능 가능성 조사](research/feasibility.md) | 구글 주소록, 구글 노트, 공지 기능, NFC 기본 교환의 조건과 위험 |
