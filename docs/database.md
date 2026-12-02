# 데이터베이스 설계

서버는 PostgreSQL 하나에 모든 데이터의 원본을 둔다. 고른 이유는 [006](decisions/006-database.md)에 있다.

- **구현됨**: 지금 실제 데이터베이스에 있는 표. 표를 만들거나 바꾼 SQL 파일은 `server/src/namecard_server/<모듈>/migrations/`에 있다.

    | 모듈 | 표 | SQL 파일 |
    |---|---|---|
    | 명함 (`cards`) | `cards`, `card_notes`, `processed_requests` | `0001_cards.sql`, `0002_card_notes.sql`, `0004_cards_owner_users.sql`(명함 주인을 사용자 번호로), `0006_processed_request_note_ids.sql` |
    | 명함 (`cards`) | `card_merges` | `0005_card_merges.sql`, `0009_card_merges_moved_links.sql` |
    | 명함 (`cards`) | `card_scans` | `0011_card_scans.sql` |
    | 명함 (`cards`) | `card_photos` | `0018_card_photos.sql`(명함 사진) |
    | 계정 (`accounts`) | `users`, `login_identities`, `login_sessions` | `0003_accounts.sql` |
    | 계정 (`accounts`) | `login_nonces` | `0007_login_nonces.sql` |
    | 계정 (`accounts`) | `deleted_accounts` | `0012_deleted_accounts.sql` |
    | 회의 기록 (`meetings`) | `meetings`, `meeting_attendees` | `0008_meetings.sql` |
    | 사용량 (`usage`) | `usage_counters`, `daily_budget` | `0010_usage.sql` |
    | 인맥 관리 (`relations`) | `relation_preferences`, `relation_groups`, `card_relations`, `contact_logs`, `relation_settings` | `0013_relations.sql`, `0016_contact_log_exchange.sql`(연락 기록 수단 "교환" 추가) |
    | 교환 (`exchanges`) | `my_cards`, `my_card_photos`, `exchange_requests` | `0014_exchanges.sql`, `0017_my_card_photos.sql`(내 전자명함 사진) |
    | 회의 녹음 (`recordings`) | `meeting_recordings` | `0015_meeting_recordings.sql` |

    - 관리용 표 하나(`schema_migrations`)는 구조 변경 실행기(`shared/migrate.py`)가 직접 만든다.
    - 처리한 요청 표는 주인이 공통이지만, 명함 기능과 함께 만들어져 지금은 명함 모듈의 첫 SQL 파일에 들어 있다.
- **계획**: 기획과 결정 기록을 바탕으로 설계한, 아직 만들지 않은 표와 열. 만들 때 바뀔 수 있다.

## 1. 관계도 (ERD)

그림 읽는 법: 실선은 부모의 번호가 자식의 기본 키 안에 들어가는 관계, 점선은 자식이 자기 번호를 따로 가진 관계다. `||`는 정확히 하나, `o|`는 없거나 하나, `o{`는 없거나 여러 개다.

### 지금 있는 표

주요 열만 그렸다.

- 명함과 회의의 주인은 사용자 표를 가리키고, 사용자를 지우면 명함, 메모, 회의가 함께 지워진다.
- 처리한 요청 표는 사용자 번호를 들고 있지만 외래 키는 없어서 선이 없다.
- 일회용 번호 표(`login_nonces`)는 로그인 전에 쓰여 사용자와 연결되지 않으므로 그리지 않았다.

```mermaid
erDiagram
    users ||..o{ login_identities : "로그인 수단 여러 개"
    users ||..o{ login_sessions : "서버 로그인 기록"
    users ||..o{ cards : "명함 여러 장"
    cards ||..o{ card_notes : "메모 여러 개"
    cards ||..o{ card_merges : "합친 기록 (남긴 명함)"
    users ||..o{ card_photos : "명함 사진"
    users ||..o{ meetings : "회의 기록"
    meetings ||--o{ meeting_attendees : "참석자"
    cards ||--o{ meeting_attendees : "참석한 회의"
    meetings ||--o| meeting_recordings : "녹음 처리 기록"
    users ||..o| relation_preferences : "인맥 관리 기본 설정"
    users ||..o{ relation_groups : "관계 분류"
    cards ||..o{ card_relations : "붙은 분류"
    relation_groups ||..o{ card_relations : "분류에 든 명함"
    cards ||..o{ contact_logs : "연락 기록"
    cards ||..o| relation_settings : "사람별 알림 설정"
    users ||..o| my_cards : "내 전자명함"
    my_cards ||--o| my_card_photos : "사진"
    users ||..o{ exchange_requests : "받은 교환 요청"
    users ||..o{ exchange_requests : "보낸 교환 요청"
    users {
        uuid id PK "사용자 번호"
        text display_name
        timestamptz deletion_requested_at "삭제 요청 시각"
    }
    login_identities {
        uuid id PK
        uuid user_id FK
        text provider "google"
        text subject "구글의 사용자 번호"
    }
    login_sessions {
        bytea token_hash PK "토큰 해시"
        uuid user_id FK
        timestamptz expires_at "만료 시각"
        timestamptz revoked_at "로그아웃 시각"
    }
    cards {
        text id PK "명함 번호"
        uuid owner_id FK "주인 (사용자 번호)"
        text name
        text company
        text[] phones "전화번호 목록"
        integer version "버전 번호"
        timestamptz created_at
    }
    card_notes {
        text id PK "메모 번호"
        text card_id FK "명함 번호"
        uuid owner_id FK "명함 주인과 같아야 함"
        text text "메모 내용"
        text source "펜 글씨, 직접 입력, 예전 정보"
        integer version "메모 버전 번호"
    }
    card_merges {
        uuid id PK "합친 기록 번호"
        uuid owner_id FK
        text target_card_id FK "남긴 명함"
        text source_card_id "지운 명함 번호 (외래 키 없음)"
        jsonb source_snapshot "지운 명함 사본"
        timestamptz undo_until "되돌리기 기한"
        jsonb moved_links "옮긴 회의 참석자"
    }
    meetings {
        uuid id PK "회의 번호"
        uuid owner_id FK
        text title
        timestamptz starts_at
        timestamptz ends_at
        text time_zone "예: Asia/Seoul"
        integer version "버전 번호"
    }
    meeting_attendees {
        uuid meeting_id PK "회의 번호"
        text card_id PK "명함 번호"
        uuid owner_id FK "회의와 명함의 주인"
    }
    processed_requests {
        uuid owner_id PK "주인 (외래 키 없음)"
        text idempotency_key PK "요청 고유 번호"
        text kind "명함 등록, 메모 추가, 합치기, 되돌리기, 회의 저장"
        jsonb request "정리한 요청 사본 (지우면 비움)"
        jsonb response "처음 돌려준 결과 사본 (지우면 비움)"
        text[] card_ids "사본에 담긴 명함 번호"
        text[] note_ids "사본에 담긴 메모 번호"
        text[] meeting_ids "사본에 담긴 회의 번호"
    }
```

처리한 요청 표는 일부러 다른 표와 연결하지 않았다. 처리한 요청 표는 처음 돌려준 결과의 **사본**을 들고 있어서, 명함이나 메모를 나중에 고쳐도 같은 요청에는 같은 답을 돌려준다. 명함이나 메모를 지우면 그 내용이 담긴 사본은 비운다(아래 processed_requests 절).

### 전체 계획

```mermaid
erDiagram
    users ||..o{ login_identities : "로그인 수단 여러 개"
    users ||..o{ login_sessions : "서버 로그인 기록"
    users ||..o{ cards : "명함 여러 장"
    cards ||..o{ card_notes : "메모 여러 개"
    cards ||..o{ card_merges : "합친 기록 (남긴 명함)"
    users ||..o{ card_scans : "촬영 인식 기록"
    users ||..o{ meetings : "회의 기록"
    users ||--o{ usage_counters : "사용량"
    cards |o..o{ card_scans : "인식 뒤 저장한 명함"
    meetings ||--o{ meeting_attendees : "참석자"
    cards ||--o{ meeting_attendees : "참석한 회의"
    cards ||..o{ contact_logs : "연락 기록"
    cards ||--o| relation_settings : "사람별 알림 설정"
    users ||--o| relation_preferences : "인맥 관리 기본 설정"
    users ||..o{ relation_groups : "관계 분류"
    relation_groups |o..o{ relation_groups : "세부 분류"
    cards ||..o{ card_relations : "붙은 분류"
    relation_groups ||..o{ card_relations : "분류에 든 명함"

    users {
        uuid id PK
        text display_name
        timestamptz deletion_requested_at "삭제 요청 시각"
    }
    login_identities {
        uuid id PK
        uuid user_id FK
        text provider "google 등"
        text subject "그 서비스의 사용자 번호"
    }
    login_sessions {
        bytea token_hash PK "토큰 해시"
        uuid user_id FK
        timestamptz expires_at
        timestamptz revoked_at
    }
    cards {
        text id PK
        uuid owner_id FK
        boolean is_mine "계획: 내 명함 여부"
        integer version
    }
    card_notes {
        text id PK
        text card_id FK
        uuid owner_id FK
        text source
    }
    card_merges {
        uuid id PK
        uuid owner_id FK
        text target_card_id FK "남긴 명함"
        jsonb source_snapshot "지운 명함 사본"
        timestamptz undo_until "되돌리기 기한"
    }
    card_scans {
        uuid id PK
        uuid owner_id FK
        text card_id FK "인식 뒤 저장한 명함"
        text image_sha256 "같은 사진 알아보기"
        text status
        integer cost_micro_usd "1건 실제 비용"
        jsonb reading "재사용 기간 동안의 결과"
    }
    meetings {
        uuid id PK
        uuid owner_id FK
        text title
        timestamptz starts_at
        text summary
    }
    meeting_attendees {
        uuid meeting_id PK, FK
        text card_id PK, FK
        uuid owner_id FK "회의·명함 주인과 같아야 함"
    }
    usage_counters {
        uuid user_id PK, FK
        text kind PK "scan, summary, speech"
        text period PK "day, month"
        date period_start PK
        integer count
    }
    daily_budget {
        date day PK
        bigint reserved_micro_usd "호출 중 예약액"
        bigint spent_micro_usd "확정 금액"
    }
    contact_logs {
        uuid id PK "폰이 만든 번호"
        uuid owner_id FK
        text card_id FK
        date contacted_on "연락한 날"
        text channel "call, sms, notice 등"
        text source "button, manual, notice"
    }
    relation_settings {
        uuid owner_id PK, FK
        text card_id PK, FK
        integer interval_days "비면 분류·기본값"
        text notify "follow, on, off"
        date snooze_until
    }
    relation_preferences {
        uuid user_id PK, FK
        boolean enabled
        integer default_interval_days
        date enabled_on
    }
    relation_groups {
        uuid id PK
        uuid owner_id FK
        uuid parent_id FK "비면 큰 분류"
        text name
        integer interval_days
        text notify
    }
    card_relations {
        uuid owner_id PK
        text card_id PK, FK
        uuid group_id PK, FK
    }
    processed_requests {
        uuid owner_id PK
        text idempotency_key PK
    }
```

운영 전체 하루 예산(`daily_budget`)과 처리한 요청(`processed_requests`)은 사용자 표에 연결하지 않는다. 이유는 아래 1.1절에 있다.

### 1.1 표와 담당 모듈

서버 코드는 기능 모듈로 나눈다 ([008](decisions/008-code-structure.md)). 표마다 담당 모듈이 하나 있고, 다른 모듈은 그 표를 직접 읽거나 쓰지 않고 담당 모듈의 공개 인터페이스를 부른다.

| 담당 모듈 | 표 | 다른 모듈을 가리키는 외래 키 | 이 모듈을 떼어 낼 때 영향 |
|---|---|---|---|
| 계정 | ① `users`<br>② `login_identities`<br>③ `login_sessions`<br>④ `login_nonces` | 없음 | 다른 모든 모듈이 `users`를 가리킨다. 떼어 내면 모든 모듈의 사용자 외래 키를 사용자 번호 값으로만 두는 방식으로 바꿔야 한다 |
| 명함 | ① `cards`<br>② `card_notes`<br>③ `card_scans`<br>④ `card_merges`<br>⑤ `card_photos` | ① `owner_id` → 계정<br>② `card_photos.source_user_id` → 계정 | 회의 참석자와 교환이 `cards`를 가리킨다. 떼어 내면 두 모듈이 명함 번호만 들고 명함 모듈의 공개 인터페이스로 내용을 받아야 한다. 명함을 합칠 때 회의 참석자 줄을 옮기는 일은 회의 기록 모듈의 공개 인터페이스를 같은 트랜잭션 안에서 부른다 |
| 회의 기록 | ① `meetings`<br>② `meeting_attendees` | ① `owner_id` → 계정<br>② `card_id` → 명함 | 명함을 지우거나 합칠 때 명함 모듈이 회의 기록 모듈의 공개 인터페이스(명함 연결 인터페이스)를 부른다. 데이터베이스의 연쇄 삭제도 남아 있어, 떼어 낼 때는 그 외래 키만 번호 값으로 바꾸면 된다 |
| 교환 | ① `my_cards`<br>② `my_card_photos`<br>③ `exchange_requests` | `user_id`, `owner_id`, `requester_id` → 계정 | ① 명함 표를 가리키지 않는다. 승인할 때 명함 모듈의 공개 인터페이스(`register`)로 양쪽 명함 목록에 저장하고, 생긴 명함 번호는 값으로만 남긴다<br>② 공개한 사진은 명함 모듈의 공개 인터페이스(`attach_received_photo`)로 복사하고, 보낸 사람이 사진을 지우거나 바꾸거나 비공개로 돌리거나 계정을 지우면 같은 공개 인터페이스(`forget_photos_from`)로 복사본을 지운다<br>③ 연락 기록은 인맥 관리 모듈의 공개 인터페이스(`record_exchange`)로 남긴다 |
| 회의 녹음 | `meeting_recordings` | ① `(owner_id, meeting_id)` → 회의 기록 | ① 회의를 지우면 데이터베이스가 함께 지우고, 메모리 저장소에서는 회의 기록 모듈이 삭제 알림 함수로 부른다<br>② 회의 확인은 회의 기록 모듈의 공개 인터페이스(`title_of`)로 한다<br>③ 떼어 내면 회의 외래 키를 번호 값으로 바꾼다 |
| 인맥 관리 | ① `relation_preferences`<br>② `relation_groups`<br>③ `card_relations`<br>④ `contact_logs`<br>⑤ `relation_settings` | ① `owner_id`, `user_id` → 계정<br>② `card_id` → 명함 | ① 명함을 합치거나 지울 때, 계정을 지울 때 명함 모듈이 인맥 관리 모듈의 공개 인터페이스(명함 연결 인터페이스)를 부른다<br>② 인맥 관리는 회의 기록 모듈의 공개 인터페이스로 회의 날짜를 읽는다<br>③ 떼어 내면 명함 외래 키를 번호 값으로 바꾸고, 회의 날짜는 공개 인터페이스로 받는다 |
| 사용량 | ① `usage_counters`<br>② `daily_budget` | `user_id` → 계정 | 사용자 외래 키 하나만 바꾸면 된다. 가장 떼어 내기 쉽다 |
| 공통 | ① `processed_requests`<br>② `schema_migrations` | 없음 | 해당 없음 |

**처리한 요청 표를 공통에 두는 이유**
- 같은 요청을 두 번 처리하지 않는 장치는 명함 등록만이 아니라 회의 기록 저장, 교환 요청에도 필요하다. 모듈마다 같은 표를 따로 만들면 같은 동시성 처리를 다섯 번 짜게 된다.
- 이 표는 다른 표를 가리키지 않고 결과 사본(JSON)만 들고 있어서, 어느 기능 모듈에도 묶이지 않는다.
- 공통은 기능 모듈에 기대면 안 되므로 `users`에 외래 키를 걸지 않는다. 계정을 지울 때는 계정 모듈이 공통 모듈의 공개 인터페이스로 그 사용자의 기록을 지운다.
- 요청 종류 열(`kind`)과 일반 이름의 사본 열(`request`, `response`)을 이미 두었다. 지금은 명함 등록과 메모 추가가 같이 쓴다 (4절 8번).

**마이그레이션 기록 표를 공통에 두는 이유**
- 구조 변경 파일은 모듈과 상관없이 번호 하나로 순서를 매긴다. 모듈 사이 외래 키가 있어서, 예를 들어 회의 참석자 표는 명함 표보다 나중에 만들어야 한다. 순서가 하나여야 이 관계를 지킬 수 있다.
- 실행기(`shared/migrate.py`)도 모든 모듈이 같이 쓰는 데이터베이스 연결 도구라 공통에 속한다.

**모듈 사이 연쇄 삭제**: 사용자를 지우면 데이터베이스가 모든 모듈의 줄을 연쇄로 지운다. 데이터베이스 안에서 일어나는 일이라 "다른 모듈의 표를 직접 쓰지 않는다"는 코드 규칙의 예외로 둔다. 모듈을 떼어 낼 때 위 표의 영향대로 다시 다룬다.

## 2. 표별 구조

표기: **PK** 기본 키, **FK** 외래 키(다른 표의 줄을 가리킴). **[다른 모듈: …]**은 다른 모듈의 표를 가리키는 외래 키다. 열이 둘 이상인 기본 키는 "기본 키(두 열 합침)"처럼 적는다.

### cards: 명함 (구현됨)

**담당 모듈**: 명함 (`cards`)

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | text | 예 | | PK. 서버가 만드는 무작위 번호(UUID를 32글자로 적은 것) |
| `owner_id` | uuid | 예 | | 주인. FK `users.id`, 사용자를 지우면 함께 지움 **[다른 모듈: 계정]** |
| `name`, `company`, `department`, `title` | text | 예 | `''` | 각 100자까지 |
| `phones` | text[] | 예 | `'{}'` | 10개까지, 번호 하나에 30자까지 |
| `email` | text | 예 | `''` | 254자까지 |
| `address`, `website` | text | 예 | `''` | 각 300자까지 |
| `created_at`, `updated_at` | timestamptz | 예 | | |
| `version` | integer | 예 | `1` | 버전 번호. CHECK `version >= 1`. 고칠 때마다 1 오른다 |

| 색인과 제약 | 이유 |
|---|---|
| `(owner_id, created_at DESC)` | 내 명함 목록을 최근 등록 순으로 빨리 읽기 |
| 고유 `(owner_id, id)` | 메모 표가 "같은 주인의 명함"만 가리키게 하는 복합 외래 키의 대상 |

- 메모는 이 표가 아니라 [card_notes](#card_notes-명함-메모-구현됨)에 둔다. 예전의 메모 칸(`memo`)은 `0002_card_notes.sql`이 직접 입력 메모로 옮긴 뒤 지웠다.

- 검사는 데이터베이스가 아니라 서버의 도메인 규칙(`cards/domain.py`)이 한다. 규칙을 한곳에서만 고치게 하기 위해서다. 규칙: ① 앞뒤 공백과 빈 전화번호를 정리한 뒤 검사 ② 이름과 회사 중 하나는 있어야 함 ③ 전화번호와 이메일 모양 검사 ④ 위 길이 상한.
- 빈 칸은 NULL이 아니라 빈 글자(`''`)로 둔다. "값이 없다"를 나타내는 방법을 하나로 맞췄다.
- 전화번호를 배열 한 칸에 둔 이유: 순서를 지켜야 하고, 늘 명함과 함께 읽고 쓴다. 번호로 사람을 찾는 기능이 생기면 색인을 붙이거나 표를 나눈다.

**명함 표에 추가할 변경 (계획)**

| 변경 | 내용 |
|---|---|
| `is_mine` boolean, 필수, 기본 `false` | 내 명함 여부. 사용자당 **최대 한 장**, 없어도 된다(부분 고유 색인 `(owner_id) WHERE is_mine`) |
| `source` text, 필수, 기본 `'manual'` | 어떻게 들어왔나. CHECK: `manual`(직접 입력), `scan`(촬영), `exchange`(교환) |
| `origin_exchange_id` uuid, 비워도 됨 | 교환으로 받은 명함이면 그 교환 번호. 고유 `(owner_id, origin_exchange_id)`로, 완료 요청을 다시 보내도 복사본이 한 장만 생긴다. 교환 모듈을 거꾸로 가리키지 않게 외래 키는 걸지 않는다 |
| 회의 참석자, 교환 표의 복합 외래 키 | 이미 있는 고유 `(owner_id, id)`를 대상으로 쓴다 |
| 이름·회사·메모 글자 검색 색인 (`pg_trgm`) | 지금 목록 검색은 앱이 명함 목록 전체를 받아 폰 안에서 거른다. 명함이 수천 장 규모가 되어 목록 받기나 검색이 느려지면 서버 검색과 함께 잰 뒤에 붙인다. 짧은 한글 검색어에서 효과가 있는지 따로 확인한다 |

### card_notes: 명함 메모 (구현됨)

**담당 모듈**: 명함 (`cards`)

명함 하나에 메모를 여러 개 붙인다. 촬영 인식이 읽은 펜 글씨도, 사용자가 직접 쓴 메모도 이 표에 한 줄씩 들어간다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | text | 예 | | PK. 서버가 만드는 무작위 번호 |
| `card_id` | text | 예 | | 붙은 명함 |
| `owner_id` | uuid | 예 | | 명함 주인. FK `(owner_id, card_id)` → `cards (owner_id, id)`, 명함을 지우면 함께 지움 |
| `text` | text | 예 | | 1자부터 2000자까지 (CHECK) |
| `source` | text | 예 | | CHECK: `handwriting`(펜 글씨, 촬영 인식), `typed`(직접 입력), `merged`(명함을 합칠 때 고르지 않은 예전 값을 적은 "예전 정보" 메모, 0005) |
| `created_at`, `updated_at` | timestamptz | 예 | | 고친 적이 있으면 두 값이 다르다 |
| `version` | integer | 예 | `1` | 메모 버전 번호. 메모를 고칠 때마다 1 오른다 |

| 색인 | 이유 |
|---|---|
| `(card_id, created_at, id)` | 명함 하나의 메모를 만든 순서로 읽기 |
| `(owner_id)` | 내 명함 목록을 읽을 때 내 메모를 한 번에 읽기 |

- 외래 키에 주인을 함께 넣어서, 남의 명함에 메모가 붙을 수 없다.
- 명함 하나에 메모는 50개까지다. 개수 확인과 저장을 한 번에 해서, 동시에 온 추가가 상한을 넘지 않는다.
- 메모를 추가하거나 고쳐도 명함의 버전 번호는 오르지 않는다. 명함 항목 수정과 메모 편집이 서로 충돌하지 않게 하기 위해서다.
- 촬영 인식은 펜 글씨를 새 `handwriting` 메모로 붙이고, 있던 메모를 덮어쓰지 않는다.
- 메모는 개인 기록이라 교환할 때 내보내지 않는다.

### processed_requests: 처리한 요청 (구현됨)


**담당 모듈**: 공통 (이유는 1.1절)

앱이 응답을 못 받아 같은 요청을 다시 보내도 명함이나 메모가 하나만 생기게 한다. 지금은 명함 등록, 메모 추가, 명함 합치기, 합치기 되돌리기, 회의 저장이 쓴다. 표를 비우고 정리하는 SQL은 `server/src/namecard_server/shared/processed_requests.py`에 있고, 명함과 회의 기록 모듈의 인프라가 부른다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `owner_id` | uuid | 예 | | 기본 키(두 열 합침). 사용자 번호지만 외래 키는 없다 |
| `idempotency_key` | text | 예 | | 기본 키(두 열 합침). 앱이 요청마다 만드는 요청 고유 번호 |
| `kind` | text | 예 | | 요청 종류. CHECK: `register_card`(명함 등록), `add_note`(메모 추가), `merge_cards`(합치기), `undo_merge`(되돌리기), `create_meeting`(회의 저장, 0008). 인맥 관리의 연락 기록은 폰이 만든 기록 번호로 중복을 막아 이 표를 쓰지 않는다 |
| `request` | jsonb | 아니오 | | 정리·검사를 마친 요청 사본. 같은 번호로 다른 요청이 오면 409로 거절하는 데 쓴다. 사본을 비우면 빈 값 |
| `response` | jsonb | 아니오 | | 처음 돌려준 결과(명함이나 메모)의 사본. 사본을 비우면 빈 값 |
| `card_ids` | text[] | 예 | `'{}'` | 응답 사본에 내용이 담긴 명함 번호 (0005) |
| `note_ids` | text[] | 예 | `'{}'` | 응답 사본에 내용이 담긴 메모 번호. 명함 등록이면 처음 메모들, 메모 추가면 그 메모, 합치기·되돌리기면 결과 명함의 메모들 (0006) |
| `meeting_ids` | text[] | 예 | `'{}'` | 응답 사본에 내용이 담긴 회의 번호. 회의를 지우면 그 기록의 사본을 비운다 (0008) |
| `forgotten_at` | timestamptz | 아니오 | | 사본을 비운 시각. CHECK: 이 값이 있을 때만 `request`와 `response`가 빈 값이다 |
| `created_at` | timestamptz | 예 | `now()` | 오래된 기록을 지울 때 기준 |

- 요청 고유 번호는 API에서 선택 사항이다. 번호를 보낸 요청만 기록한다. 지금 앱은 늘 보낸다.
- 기본 키에 요청 종류는 들어 있지 않다.
  - 같은 번호로 종류가 다른 요청이 오면 "다른 요청"으로 보고 409로 거절한다.
  - 다른 모듈이 남긴 기록(예: 명함 등록 번호로 회의 저장)도 같다.
  - 개발용 메모리 저장소는 모듈마다 기록을 따로 두어 이 경우가 생기지 않는다.
- PostgreSQL 저장소에서는 명함이나 메모 저장과 이 기록 저장을 한 트랜잭션으로 묶어, 하나만 남는 일이 없다.
- 기본 키에 주인을 넣어서, 다른 사용자가 같은 요청 번호를 써도 섞이지 않는다.
- `owner_id`는 0004에서 `uuid`로 맞췄다. 이 표는 공통 모듈 소유라 계정 모듈에 기대지 않도록 외래 키를 걸지 않았다.
- 계정을 지울 때는 명함 모듈과 회의 모듈이 공통 모듈의 공개 인터페이스(`delete_by_owner`)로 그 사용자의 기록을 모두 지운다. 외래 키가 없어서 사용자를 지워도 연쇄 삭제되지 않기 때문이다.

**지운 내용의 사본 비우기**
- 명함을 지우면(합치기로 지워진 명함 포함) `card_ids`에 그 명함이 있는 기록의 사본을 같은 트랜잭션에서 비운다. 메모를 지우면 `note_ids`에 그 메모가 있는 기록의 사본을 비운다. 메모 하나를 지워도 같은 명함의 다른 기록은 그대로 둔다.
- 사본을 비운 기록에 같은 요청 번호가 다시 오면 410 `request_result_gone`으로 답한다. 404를 쓰면 "번호가 틀렸다"와 구별되지 않는다. 앱은 410을 받으면 "앞 요청은 성공했고 결과는 그 뒤에 지워졌다"로 보고 다시 보내지 않는다.
- 합칠 때 지운 명함의 등록 기록은 비우고, 되돌려서 그 명함이 되살아나도 다시 채우지 않는다. 되살린 명함은 되돌리기 응답으로 이미 받았다.

| 색인 | 이유 |
|---|---|
| `(created_at)` | 24시간이 지난 기록을 지우는 정리 작업 (0005) |

- 서버가 켜져 있는 동안 1시간마다 24시간 지난 기록을 지운다(`main.py`의 정리 작업). 실패하면 로그만 남기고 다음 주기에 다시 한다.
- 서버를 여러 대로 늘리면 같은 정리를 서버마다 하게 된다. 지우는 일이라 겹쳐도 결과는 같다.
- 24시간이 지난 뒤 같은 요청 번호로 다시 보내면 기록이 지워져 새 요청으로 처리된다. 예: 응답을 못 받은 명함 등록을 하루 뒤에 다시 보내면 명함이 한 장 더 생긴다. 드문 일이고, 생기면 같은 사람 합치기로 정리할 수 있다.
- 기록을 넣으려다 "이미 있음"이 됐는데 다시 읽기 전에 정리 작업이 그 기록을 지웠으면, 서버가 기록을 다시 넣는다.
- DB 없이 메모리 저장소로 돌 때(개발과 시험)는 회의 모듈의 처리 기록이 따로 있어 정리 대상에서 빠진다. 서버를 다시 켜면 사라진다.

### schema_migrations: 적용한 구조 변경 기록 (구현됨, 관리용)

**담당 모듈**: 공통

| 열 | 타입 | 필수 | 기본값 | 설명 |
|---|---|---|---|---|
| `name` | text | 예 | | PK. 적용한 SQL 파일 이름 (예: `0001_cards.sql`) |
| `applied_at` | timestamptz | 예 | `now()` | 적용 시각 |

### users: 사용자 (구현됨)

**담당 모듈**: 계정 (`accounts`)

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK |
| `display_name` | text | 예 | `''` | 앱에 보일 이름. CHECK 100자 이하 |
| `created_at` | timestamptz | 예 | `now()` | 가입 시각 |
| `deletion_requested_at` | timestamptz | 아니오 | | 계정 삭제 요청 시각. 비어 있으면 정상 계정. 값이 있으면 로그인을 막는다(403, 되살리기를 고르면 지운다). 이 시각에서 30일이 지나면 정리 작업이 계정을 완전히 지운다 |

| 색인 | 이유 |
|---|---|
| `(deletion_requested_at)` 값이 있는 줄만 | 정리 작업이 유예 기간이 끝난 계정을 찾는다 (`0012_deleted_accounts.sql`) |

- 이메일은 여기 두지 않는다. 로그인 판단은 로그인 수단 표의 서비스 사용자 번호로만 한다.
- 로그인 흐름: 앱이 구글 ID 토큰을 보냄 → 서버가 검증하고 그 안의 사용자 고유 번호(`sub`)로 로그인 수단 표에서 사용자를 찾음(없으면 가입) → 서버가 로그인 토큰을 발급하고 해시를 `login_sessions`에 저장 → 이후 요청은 그 토큰으로 사용자 번호를 얻는다. 같은 구글 계정으로 동시에 처음 로그인해도 사용자는 한 명만 생긴다.

### login_identities: 로그인 수단 (구현됨)

**담당 모듈**: 계정 (`accounts`)

사용자 한 명에 구글, 나중에 카카오처럼 여러 줄을 연결한다. 이유는 [007](decisions/007-google-login.md)에 있다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK |
| `user_id` | uuid | 예 | | FK `users.id`. 사용자를 지우면 함께 지움 |
| `provider` | text | 예 | | CHECK 허용 목록 (지금은 `google`) |
| `subject` | text | 예 | | 그 서비스가 준 사용자 고유 번호(구글의 `sub`). CHECK 1–255자 |
| `email` | text | 아니오 | | 보여 주기용. 구글이 확인한 이메일만 넣는다. CHECK 320자 이하. 바뀔 수 있어 로그인 판단에 쓰지 않는다 |
| `created_at`, `last_login_at` | timestamptz | 예 | `now()` | |

| 색인 | 이유 |
|---|---|
| `(provider, subject)` 고유 | 같은 구글 계정이 두 사용자에 붙지 않게. 로그인할 때 이 값으로 사용자를 찾는다 |
| `(user_id)` | 내 계정에 연결된 로그인 수단 목록 |

### login_sessions: 서버 로그인 기록 (구현됨)

**담당 모듈**: 계정 (`accounts`)

로그인할 때 서버가 앱에 주는 로그인 토큰의 기록이다. 토큰 원문은 저장하지 않는다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `token_hash` | bytea | 예 | | PK. 토큰의 SHA-256 해시. CHECK 정확히 32바이트 |
| `user_id` | uuid | 예 | | FK `users.id`. 사용자를 지우면 함께 지움 |
| `created_at` | timestamptz | 예 | | 발급 시각 |
| `expires_at` | timestamptz | 예 | | 만료 시각. CHECK 발급 시각보다 뒤. 기본 30일(설정 `NAMECARD_SESSION_TTL_DAYS`) |
| `revoked_at` | timestamptz | 아니오 | | 로그아웃한 시각. 값이 있으면 그 토큰은 바로 무효 |

| 색인 | 이유 |
|---|---|
| `(token_hash)` 기본 키 | 요청마다 토큰 해시로 기록을 찾는다 |
| `(user_id)` | 계정 삭제 때 그 사용자의 기록을 모두 폐기 |

- 토큰은 256비트 무작위 값이라 맞혀 볼 수 없다. 그래서 느린 비밀번호용 해시 대신 SHA-256을 쓴다.
- 데이터베이스가 유출돼도 해시만으로는 로그인할 수 없다.
- 만료되거나 폐기된 줄을 지우는 정리 작업은 아직 없다.

### login_nonces: 구글 로그인 일회용 번호 (구현됨)

**담당 모듈**: 계정 (`accounts`)

앱이 구글 로그인을 하기 직전에 서버가 내주는 일회용 번호(nonce)의 기록이다. 앱은 이 번호를 구글 로그인 요청에 싣고, 구글은 받은 번호를 신원 증명(ID 토큰) 안에 넣어 준다.

서버는 신원 증명 속 번호가 이 표에 있고, 기한 안이며, 아직 쓰이지 않았을 때만 로그인을 받는다. 구글 신원 증명은 약 1시간 유효해서, 이 검사가 없으면 훔친 신원 증명을 그동안 다시 보내 로그인할 수 있다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `nonce_hash` | bytea | 예 | | PK. 번호의 SHA-256 해시. CHECK 정확히 32바이트. 원문은 저장하지 않는다 |
| `created_at` | timestamptz | 예 | | 내준 시각 |
| `expires_at` | timestamptz | 예 | | 기한. 내준 뒤 10분. CHECK 내준 시각보다 뒤 |
| `used_at` | timestamptz | 아니오 | | 로그인에 쓴 시각. 값이 있으면 다시 쓸 수 없다 |

| 색인 | 이유 |
|---|---|
| `(nonce_hash)` 기본 키 | 로그인할 때 번호 해시로 줄을 찾는다 |
| `(expires_at)` | 기한이 지난 줄을 지우는 정리 작업 |

- 사용 처리는 `UPDATE ... WHERE used_at IS NULL AND expires_at > 지금` 한 문장이다. 같은 번호로 동시에 로그인해도 줄 잠금 때문에 한 요청만 성공한다.
- 사용 처리는 가입·로그인 토큰 발급과 같은 트랜잭션이다. 뒤 단계가 실패하면(예: 계정 삭제 진행 중) 번호도 쓰이지 않은 채로 돌아간다.
- 기한이 지난 줄은 새 번호를 내줄 때마다 지운다. 이 주소는 로그인 없이 부를 수 있어서, 반복 호출을 막는 요청 횟수 제한은 서버를 올릴 때 함께 정한다.

### deleted_accounts: 삭제 계정 최소 기록 (구현됨)

**담당 모듈**: 계정 (`accounts`)

계정을 완전히 지울 때 남기는 최소 기록이다. 탈퇴했다가 같은 달에 다시 가입해 무료 인식 한도를 다시 받는 일을 막고, 탈퇴 현황을 파악하는 데 쓴다. 이 기록으로 사용자나 데이터를 되살리지 않는다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | bigint | 예 | 자동 증가 | PK |
| `user_id` | uuid | 예 | | 지운 사용자 번호. 사용자 줄은 없으므로 외래 키를 걸지 않는다 |
| `identity_fingerprint` | bytea | 아니오 | | 구글 사용자 고유 번호의 지문(HMAC-SHA256, 서버 비밀 키 사용). CHECK 정확히 32바이트. 원래 번호는 저장하지 않는다. 로그인 수단이 없던 개발용 사용자는 비어 있다 |
| `created_at` | timestamptz | 예 | | 가입 시각 |
| `deletion_requested_at` | timestamptz | 예 | | 삭제 요청 시각 |
| `deleted_at` | timestamptz | 예 | | 완전히 지운 시각 |
| `scan_month` | date | 아니오 | | 지운 달의 첫날(한국 시간) |
| `scan_month_count` | integer | 예 | `0` | 그달의 명함 인식 횟수. CHECK 0 이상 |

| 색인 | 이유 |
|---|---|
| `(identity_fingerprint, deleted_at DESC)` 지문이 있는 줄만 | 다시 가입할 때 같은 구글 계정의 가장 최근 기록을 찾는다 |
| `(deleted_at)` | 1년이 지난 기록을 지우는 정리 작업 |

- 지문 비밀 키는 서버 설정 `NAMECARD_ACCOUNT_FINGERPRINT_KEY`다. 운영 환경에서는 없으면 서버가 켜지지 않는다. 키를 바꾸면 그 전에 지운 계정과 지문이 맞지 않는다.
- 다시 가입할 때 지운 달이 지금 달과 같으면 그 횟수를 새 사용자의 이번 달 횟수로 올린다(이미 더 크면 그대로). 하루 횟수는 이어받지 않는다.
- 보관 기간은 1년이다(`NAMECARD_DELETED_ACCOUNT_RETENTION_DAYS`). 법적 의무가 아니라 운영 정책으로 정한 기간이다. 1시간마다 도는 정리 작업이 지난 줄을 지운다.

### card_merges: 명함 합친 기록 (구현됨)

**담당 모듈**: 명함 (`cards`)

같은 사람의 명함 두 장을 한 장으로 합친 기록이다.

- 합치는 방식은 "한 장을 남기고, 다른 한 장의 메모와 연결을 옮긴 뒤 지운다"이다.
- 지운 명함의 사본은 이 표에 두고, 되돌리기 기한(4절 10번)이 지나면 서버의 1시간 주기 정리 작업이 이 줄을 지운다.
- 흐름은 [흐름도 7번](flows.md#7-같은-사람-명함-합치기)에 있다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK |
| `owner_id` | uuid | 예 | | FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `target_card_id` | text | 예 | | 남긴 명함. 복합 FK `(owner_id, target_card_id)` → `cards(owner_id, id)`. 남긴 명함을 지우면 이 기록도 함께 지운다 |
| `source_card_id` | text | 예 | | 지운 명함의 번호. 명함이 이미 지워졌으므로 외래 키는 없다. 되돌릴 때 같은 번호로 되살린다 |
| `source_snapshot` | jsonb | 아니오 | | 지운 명함의 모든 칸, 버전 번호, 만든 시각, 들어온 경로(`source`, `origin_exchange_id`). 되돌리면 비운다 |
| `target_before` | jsonb | 아니오 | | 합치기 전 남긴 명함의 칸 값. 되돌릴 때 쓰고, 되돌리면 비운다 |
| `target_version_after` | integer | 예 | | 합친 직후 남긴 명함의 버전 번호. 되돌릴 때 그사이 고쳤는지 확인한다 |
| `moved_note_ids` | text[] | 예 | `'{}'` | 지운 명함에서 옮긴 메모 번호. 되돌릴 때 돌려보낸다 |
| `past_info_note_id` | text | 아니오 | | 합칠 때 만든 "예전 정보" 메모 번호 (4절 11번) |
| `moved_scan_ids` | uuid[] | 예 | `'{}'` | 계획: 촬영 인식 기록 표가 생길 때 추가한다. 옮긴 촬영 인식 기록 번호 |
| `moved_links` | jsonb | 예 | `'[]'` | 옮긴 회의 참석자 줄 (0009). 회의마다 회의 번호와 "남긴 명함이 원래부터 그 회의에 있었는지"(`[{"meeting_id", "already_attended"}]`). 모양은 회의 기록 모듈이 정하고, 명함 모듈은 그대로 저장했다가 되돌릴 때 돌려준다 |
| `created_at` | timestamptz | 예 | `now()` | 합친 시각 |
| `undo_until` | timestamptz | 예 | | 되돌리기 기한 |
| `undone_at` | timestamptz | 아니오 | | 되돌린 시각. 값이 있으면 다시 되돌릴 수 없다 |

| 색인과 제약 | 이유 |
|---|---|
| `(owner_id, created_at DESC)` | 내 합친 기록 목록 |
| `(undo_until)` | 기한이 지난 기록을 지우는 정리 작업 |
| `(owner_id, target_card_id)` | 남긴 명함 화면에서 "되돌리기" 버튼을 보일지 확인 |

구현(0005)과 위 설계의 차이:

- 칸을 고르지 않으면 나중에 저장한 명함의 값을 쓰고, 그 값이 비어 있으면 먼저 저장한 명함의 값을 쓴다.
- "둘 다 내 명함이 아님"(`is_mine`) 확인은 그 칸이 아직 없어서 하지 않는다. 내 명함 기능을 만들 때 넣는다.
- 기한 지난 기록을 지우는 정리 함수는 있지만 아직 아무도 부르지 않는다(처리한 요청 기록 정리와 같이 정한다).
- 주소: `GET /cards/{id}/merge-candidates`(후보 최대 5장과 이유), `POST /cards/merges`, `POST /cards/merges/{merge_id}/undo`, `GET /cards/{id}/merges`(아직 되돌릴 수 있는 기록).
- 새 오류: 422 `invalid_merge`, 404 `merge_not_found`, 409 `merge_already_undone`·`merge_undo_expired`.
- 개발용 메모리 저장소는 같은 요청 번호로 서로 다른 합치기가 동시에 오면, 거절된 쪽의 합치기를 되돌리지 못한다. PostgreSQL에서는 한 트랜잭션이라 생기지 않는다.

**남길 명함과 칸 값**
- 남기는 쪽은 먼저 저장한 명함(예전 명함)이다.
  - 회의와 촬영 기록이 이미 그 명함에 붙어 있을 가능성이 커서 옮길 양이 적다.
  - 칸 값의 기본은 새 명함 값이고, 사용자가 칸마다 바꾼다.
  - 앱에는 "어느 번호를 남기는지"가 보이지 않으므로 사용자가 고를 필요가 없다.
- 앱은 칸마다 "어느 명함의 값"인지만 보낸다. 서버는 잠근 두 명함에서 그 값을 꺼내 새 칸 값을 만들고, 명함 등록과 같은 도메인 검사를 다시 한다.
- 전화번호: 두 명함의 번호를 합쳐 중복을 뺀다. 10개를 넘으면 비교 화면에서 남길 10개를 고르게 하고, 빠진 번호는 "예전 정보" 메모에 적는다.

**합칠 때 서버가 하는 일** (한 트랜잭션)
1. 요청 고유 번호부터 본다.
   - 같은 사용자의 같은 번호로 이미 처리한 합치기가 있으면, 명함이 있는지 보기 전에 처음 결과를 그대로 돌려준다.
   - 그래야 성공한 합치기의 응답만 끊긴 뒤 다시 보내도 404가 나지 않는다.
   - 같은 번호로 다른 내용이 오면 지금 규칙대로 409다.
   - 합치기와 되돌리기는 요청 고유 번호가 필수다.
   - 요청 종류에 `merge_cards`, `undo_merge`를 추가한다.
2. 두 명함을 번호 순서로 잠근다(`SELECT … FOR UPDATE`). 순서를 고정해서, 두 폰이 같은 두 장을 반대 방향으로 동시에 합쳐도 서로 기다리다 멈추지 않는다.
3. 확인 순서: ① 둘 다 있고 요청한 사용자의 명함(아니면 404) ② 서로 다른 명함 ③ 둘 다 내 명함(`is_mine`)이 아님(아니면 422) ④ 앱이 보낸 두 버전 번호가 지금과 같음(아니면 409) ⑤ 최종 메모 개수 확인(아래 6번에서 만들 메모까지 센다. 50개를 넘으면 422, 4절 12번)
4. 남긴 명함의 칸을 바꾸고 버전 번호를 1 올린다.
5. 지운 명함의 메모와 촬영 인식 기록을 남긴 명함으로 옮긴다. 옮기는 메모의 버전 번호를 1 올려서, 예전 화면에서 보낸 메모 수정이 409를 받게 한다. 회의 참석자 줄은 회의 기록 모듈의 공개 인터페이스로 옮긴다. 회의마다 "남긴 명함에 새로 붙인 줄"인지 "남긴 명함이 원래부터 그 회의에 있었는지"를 기록에 남긴다(되돌리기에 필요).
6. 고르지 않은 예전 값이 있으면 "예전 정보" 메모를 하나 만든다 (4절 11번). 칸 길이 상한을 모두 더해도(이름·회사·부서·직함 각 100자, 이메일 254자, 주소·홈페이지 각 300자, 전화번호 10개×30자) 설명 글자를 포함해 메모 상한 2000자 안에 들어간다.
7. 이 표에 기록을 남기고 지운 명함을 지운다.
   - 처리한 요청 기록도 같은 트랜잭션에 쓴다.
   - 처리한 요청 기록의 응답 사본에는 합친 명함과 합친 기록 번호만 넣고, 지운 명함 사본은 넣지 않는다.
   - 지운 명함이 담긴 이전 기록(그 명함의 등록 등)의 사본은 이때 비운다.

**되돌리기**
1. 요청 고유 번호부터 본다(합치기와 같은 규칙).
2. 잠금 순서는 모든 경로에서 "명함 먼저, 합친 기록 나중"으로 맞춘다. 되돌리기는 남긴 명함을 먼저 잠그고 합친 기록을 잠근다. 명함 삭제도 명함을 먼저 잠그고 연쇄 삭제로 기록을 지우므로 같은 순서다.
3. 잠근 뒤 다시 확인: ① 기록과 남긴 명함이 요청한 사용자의 것(남긴 명함이 지워졌으면 기록도 이미 없어 404) ② `undone_at`이 비어 있음(아니면 409) ③ 기한이 지나지 않음. 기한은 트랜잭션 시작 시각(`now()`)이 아니라 잠근 뒤의 실제 시각(`clock_timestamp()`)으로 판정한다(지났으면 409)
4. 지운 명함을 사본으로 같은 번호에 되살린다. 버전 번호는 사본의 버전 번호보다 1 크게 해서, 합치기 전에 열어 둔 수정 화면이 409를 받게 한다. 같은 번호의 명함이 이미 있으면(있을 수 없지만) 전체를 되돌리고 409다.
5. 옮긴 메모 중 아직 남긴 명함에 붙어 있는 것만 돌려보낸다. 그사이 지운 메모는 되살리지 않는다. 합친 뒤 새로 붙인 메모는 남긴 명함에 남는다.
6. 회의 참석자: 새로 붙인 줄은 되살린 명함으로 돌려보내고, 원래부터 있던 줄은 그대로 두고 되살린 명함 줄을 하나 더한다. 회의가 지워졌거나 사용자가 남긴 명함을 그 회의 참석자에서 뺐으면 건너뛴다(두 명함 모두 참석했던 회의도 같다). 줄을 하나 더하면 참석자 상한(50명)을 넘는 회의도 건너뛴다.
7. 남긴 명함의 칸은 합친 뒤 고친 적이 없을 때(버전 번호가 `target_version_after`와 같을 때)만 합치기 전 값으로 되돌리고 버전 번호를 1 올린다. 고쳤으면 칸은 그대로 두고, 앱이 그 사실을 알린다.
8. "예전 정보" 메모는 만든 뒤 고친 적이 없으면(메모 버전 번호가 1) 지우고, 고쳤으면 남긴다.
9. `undone_at`을 채우고 지운 명함 사본을 비운다(`source_snapshot`, `target_before`를 빈 값으로).

**이어서 합치기**: A를 B로 합친 뒤 B를 C로 합치면 B가 지워지면서 첫 기록도 연쇄로 지워져, 첫 합치기는 더 이상 되돌릴 수 없다. 첫 판에서는 이것을 허용하고, 되돌리기 기한 안의 기록이 있는 명함을 다시 합치거나 지울 때 앱이 "이전 합치기는 되돌릴 수 없게 됩니다"를 보여 준다. 여러 단계를 차례로 되돌리는 기능은 만들지 않는다.

**보관과 정리**
- 정리 작업이 하루 한 번 기한이 지난 기록을 지운다. 그래서 지운 명함 사본은 길어야 "기한 + 하루"까지 남는다.
- 처리한 요청 기록의 보관 기간은 4절 6번을 따른다. 위 7번처럼 응답 사본에 지운 명함 내용을 넣지 않으므로, 기한이 지난 뒤 사본이 처리한 요청 기록에 남지 않는다.
- "예전 정보" 메모는 사용자의 메모이므로 기한과 상관없이 남는다. 사용자가 지울 수 있다.
- 계정을 지우면 기록도 연쇄로 지워진다. 백업에서 되살릴 때의 처리는 백업 방식을 정할 때 함께 정한다.

**함께 고친 코드** (구현됨)
- 메모 수정·삭제는 지금 "메모가 그 명함 것인지"를 먼저 읽고, 실제 쓰기에서는 명함 번호를 다시 확인하지 않는다. 합치기가 그 사이 메모를 옮기면 예전 명함 주소로 보낸 수정이 옮긴 메모를 고칠 수 있다. 쓰기 조건에 주인과 명함 번호를 넣는다.
- 명함 목록은 지금 명함과 메모를 두 번에 나눠 읽는다.
  - 그 사이 합치기가 끝나면 한 응답에 합치기 전 명함과 합친 뒤 메모가 섞일 수 있다.
  - 두 읽기를 같은 시점으로 묶는다.
  - 구현에서는 격리 수준을 바꾸지 않고 명함과 메모를 JOIN 한 문장으로 읽었다.

**다른 기능에 주는 영향**

- 교환으로 받은 명함을 합쳐 지우면 `origin_exchange_id`도 함께 사라진다. 그러면 지금 계획한 "고유 `(owner_id, origin_exchange_id)`로 교환 완료 재요청에도 한 장만" 장치가 다시 한 장을 만들 수 있다.
    - 교환 모듈은 완료를 다시 요청받으면 명함이 있는지가 아니라 교환 상태(`completed`)를 먼저 보고 처음 결과를 돌려줘야 한다.
    - 구현에서는 교환 요청 줄에 승인 상태와 생긴 명함 번호를 남기고, 다시 승인하면 그 결과를 돌려준다([exchange_requests](#exchange_requests-교환-요청-구현됨)).
- 교환 표가 가리키는 것은 양쪽의 내 명함뿐이고 내 명함은 합칠 수 없으므로, 합치기가 교환 표의 연결을 지우는 일은 없다.
- 회의 참석자는 회의 기록 모듈과 함께 붙였다(위 5번과 되돌리기 6번).
    - 명함 모듈은 회의 기록을 모르고, 조립(`main.py`)에서 넘긴 "명함 연결 인터페이스"(`CardLinks`)만 부른다.
    - 합칠 때는 두 명함을 먼저 잠근 뒤 참석자 줄을 옮기고, 합치기가 거절되면 옮긴 줄을 돌려놓는다.
    - 교환, 촬영 인식 연동은 그 모듈이 생길 때 붙인다.
    - `merged` 메모 출처와 `merge_cards`·`undo_merge` 요청 종류는 합치기와 함께 추가하고, 서버의 메모 출처 목록과 앱의 메모 표시도 함께 고친다.
- 후보 찾기는 요청한 사용자의 명함 안에서만 한다. 다른 사용자의 명함 정보는 후보 찾기에도, 칸 채우기에도 쓰지 않는다.

### card_scans: 촬영 인식 기록 (구현됨)

**담당 모듈**: 명함 (`cards`). 마이그레이션 `cards/migrations/0011_card_scans.sql`

명함 사진을 AI로 읽은 한 번의 시도. 실패해도 남긴다. 모델 비교와 비용 측정에 쓴다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK |
| `owner_id` | uuid | 예 | | FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `card_id` | text | 아니오 | | 사용자가 결과를 확인해 저장하면 채울 칸(아직 채우지 않는다). 복합 FK `(owner_id, card_id)` → `cards(owner_id, id)`로 남의 명함을 가리키지 못하게 한다. 명함을 지우면 `card_id`만 비운다 |
| `image_sha256` | text | 예 | | 보낸 사진 바이트의 SHA-256(16진수 64자). 같은 사진을 다시 보냈는지 알아보는 데만 쓴다 |
| `model` | text | 예 | | 사용한 모델 이름 |
| `status` | text | 예 | `'pending'` | CHECK: `pending`(처리 중), `done`(성공), `failed`(실패), `refused`(모델이 응답 거절), `truncated`(응답 길이 초과) |
| `input_tokens`, `output_tokens`, `cache_write_tokens`, `cache_read_tokens` | integer | 아니오 | | CHECK 0 이상. AI 서비스가 실패 응답을 보냈거나, 연결이 끊기거나 응답 시간이 지나 모르면 비어 있음 |
| `cost_micro_usd` | integer | 아니오 | | 실제 비용(100만분의 1달러 단위). 요금이 났는지 모르면 예상 최대 비용. CHECK 0 이상. 정수라 더할 때 오차가 없다 |
| `error_code` | text | 아니오 | | 실패 이유 분류(예: `refusal`, `max_tokens`, `timeout`, `connection`, `api_529`, `limit`, `abandoned`) |
| `reading` | jsonb | 아니오 | | 인식 결과(칸 값, 펜 글씨, 칸 밖 글자). 같은 사진을 다시 보내면 이것을 돌려준다. 1시간이 지난 결과는 서버가 10분마다 비운다 |
| `created_at` | timestamptz | 예 | | |
| `finished_at` | timestamptz | 아니오 | | 처리 중이면 비어 있음. CHECK `finished_at >= created_at` |

- **사진 원본 열은 두지 않는다.** 서버는 사진을 읽은 뒤 버린다.
- **같은 사진 동시 처리 막기**: 처리 중(`pending`)인 줄에만 고유 `(owner_id, image_sha256)`를 둔다. 같은 사진이 처리 중이면 두 번째 요청은 넣지 못하고 "처리 중"으로 답한다. 2분 넘게 처리 중으로 남은 줄(서버가 도중에 멈춘 경우)은 다음 요청이 `failed`(`abandoned`)로 닫는다.
- 색인: ① `(owner_id, created_at DESC)` 내 인식 기록과 사용자별 집계 ② `(owner_id, image_sha256, created_at DESC)` 같은 사진의 이전 결과 찾기 ③ 처리 중 고유 색인 ④ `(owner_id, card_id)` 명함을 지울 때 연결을 빨리 찾기 ⑤ `reading`이 남은 줄의 `created_at` 결과 비우기.

### meetings: 회의 기록 (구현됨)

**담당 모듈**: 회의 기록 (`meetings`)

원본은 서버에 두고, 기기 캘린더에는 사본을 쓴다 ([004](decisions/004-calendar.md)).

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK. 고유 `(owner_id, id)`도 둔다(참석자 표의 복합 외래 키 대상) |
| `owner_id` | uuid | 예 | | FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `title` | text | 예 | | |
| `starts_at`, `ends_at` | timestamptz | 예 | | CHECK `ends_at >= starts_at` |
| `time_zone` | text | 예 | | 예: `Asia/Seoul`. `timestamptz`는 시간대 이름을 남기지 않으므로 따로 둔다. 캘린더에 쓸 때 필요. 이름이 맞는지는 서버가 검사 |
| `body` | text | 예 | `''` | 직접 쓴 글이나 녹음을 바꾼 글 |
| `summary` | text | 예 | `''` | 요약. 사용자가 고칠 수 있다 |
| `version` | integer | 예 | `1` | 버전 번호. CHECK `version >= 1` |
| `created_at`, `updated_at` | timestamptz | 예 | | |

- 색인: `(owner_id, starts_at DESC)`. 내 회의 목록용.
- 녹음 파일은 글로 바꾼 뒤 지우는 안을 기준으로, 녹음 열은 두지 않았다. 녹음 처리 상태와 전체 글, 요약은 [meeting_recordings](#meeting_recordings-회의-녹음-처리-기록-구현됨)에 둔다. 녹음 요약은 사용자가 [요약을 회의 내용에 넣기]를 누르고 저장할 때만 이 표의 `summary`에 들어간다.
- 기기 캘린더에 쓰는 사본에는 기본으로 제목과 참석자만 넣고, 요약은 사용자가 고를 때만 넣는다. 어느 캘린더에 썼는지와 일정 번호는 서버가 아니라 폰에 둔다 (4절 3번). 앱 저장과 캘린더 쓰기의 성공 여부는 따로 표시한다.

### meeting_recordings: 회의 녹음 처리 기록 (구현됨)

**담당 모듈**: 회의 녹음 (`recordings`)

회의 하나에 녹음 기록 하나. 녹음 파일은 서버 디스크에 잠깐 두고 글로 바꾸면 바로 지운다 ([009](decisions/009-speech-to-text.md)). 이 표에는 파일이 없다.

아래 그림은 녹음 기록의 처리 상태가 바뀌는 순서다.

![회의 녹음 처리 상태 변화](images/overview/recording-states.svg)

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK. 녹음 파일 이름으로도 쓴다. 다시 올리면 새 번호로 바뀐다 |
| `owner_id`, `meeting_id` | uuid | 예 | | FK `(owner_id, meeting_id)` → `meetings (owner_id, id)`. 함께 지움 **[다른 모듈: 회의 기록]**. 고유 `(owner_id, meeting_id)` |
| `status` | text | 예 | | `transcribing`(글로 바꾸는 중), `summarizing`(요약 중), `done`(완료), `failed`(실패) |
| `duration_seconds` | integer | 예 | | 0부터 10800(3시간)까지. 올릴 때는 앱이 잰 길이, 글로 바꾼 뒤에는 실제 길이 |
| `transcript` | text | 예 | `''` | 전체 글. 40만 자까지 |
| `summary` | text | 예 | `''` | 요약. 5000자까지(회의 요약 칸과 같음) |
| `error` | text | 예 | `''` | 실패 이유(사용자에게 보이는 문구). 500자까지 |
| `upload_key` | uuid | 아니요 | | 앱이 녹음 한 건마다 만든 번호. 응답을 못 받은 앱이 같은 녹음을 다시 보내면 분량을 다시 잡지 않고 이 기록을 그대로 돌려준다 |
| `billed_minutes` | integer | 예 | `0` | 올릴 때 잡은 녹음 분량(분). 0부터 180까지 |
| `billed_on` | date | 아니요 | | 분량을 잡은 날(한국 시간). 글로 바꾸는 중에 서버가 다시 켜지면 이 날의 한도에서 `billed_minutes`를 돌려준다 |
| `created_at`, `updated_at` | timestamptz | 예 | | |

- 색인: 처리 중인 줄(`transcribing`, `summarizing`)만 담은 부분 색인. 서버를 켤 때 끊긴 처리를 실패로 바꾸는 데 쓴다.
- 처리 중일 때 다시 올리면 거절한다(409). 끝났거나 실패한 기록은 새 녹음으로 바뀐다.
- 계정을 지우면 회의와 함께 지워진다. 계정 삭제 순서에서 회의보다 먼저 이 모듈의 공개 인터페이스를 불러 남은 녹음 파일도 지운다.
- 녹음 분량 한도는 사용량 표(`usage_counters`, 종류 `speech`)에 분 단위로 센다. 요약은 녹음 한 건에 한 번(종류 `summary`, [요약 다시 하기] 포함)으로 세고, 유료 요약 모델의 비용은 호출마다 운영 전체 하루 예산(`daily_budget`)에 넣는다.

### meeting_attendees: 회의 참석자 (구현됨)

**담당 모듈**: 회의 기록 (`meetings`)

회의 하나에 명함 여러 장, 명함 하나에 회의 여러 개를 잇는 연결 표.

| 열 | 타입 | 필수 | 제약과 설명 |
|---|---|---|---|
| `meeting_id` | uuid | 예 | 기본 키(두 열 합침) |
| `card_id` | text | 예 | 기본 키(두 열 합침) |
| `owner_id` | uuid | 예 | 회의와 명함의 주인 |

| 외래 키 | 지울 때 |
|---|---|
| `(owner_id, meeting_id)` → `meetings(owner_id, id)` | 회의를 지우면 함께 지움 |
| `(owner_id, card_id)` → `cards(owner_id, id)` **[다른 모듈: 명함]** | 명함을 지우면 이 줄만 지움 |

- 두 외래 키에 주인을 함께 넣어서, A의 회의에 B의 명함이 연결되는 일을 데이터베이스가 막는다.
- 색인: `(owner_id, card_id)`. 명함 화면의 "이 사람과 한 회의 목록"용.

구현(0008)과 위 설계의 차이와 정한 것:

- 칸 상한: 제목 1–200자, 본문 20,000자, 요약 5,000자, 참석자 50명. 회의 길이는 7일까지(잘못 넣은 시각을 막기 위해). 시각은 시간대가 붙은 값만 받고 UTC로 저장한다.
- 참석자는 0명도 받는다(참석자 명함을 모두 지운 회의가 남을 수 있어서). "한 명 이상"은 앱 화면 규칙이다.
- 명함을 지우면: 명함 서비스가 지우기 전에 회의 기록 모듈의 공개 인터페이스로 참석자 줄을 지우고, 데이터베이스 외래 키의 연쇄 삭제도 둔다. 회의는 남는다.
- 명함을 합치면: 지울 명함의 참석자 줄을 남길 명함으로 옮기고, 남길 명함이 이미 있던 회의는 지울 명함의 줄만 뺀다. 되돌리면 되살린 명함으로 돌려보낸다. 그사이 회의를 지웠거나 남긴 명함을 참석자에서 뺐으면 건너뛴다.
- 메모리 저장소(데이터베이스 없이 띄울 때와 시험용)는 트랜잭션이 없어, 합치기가 실패해 참석자 줄을 돌려놓을 때도 버전 번호가 오른다. PostgreSQL에서는 트랜잭션이 되돌려져 오르지 않는다.
- 명함 합치기, 되돌리기, 명함 삭제로 참석자 줄이 바뀐 회의는 버전 번호를 1 올리고 고친 시각을 바꾼다. 바뀌기 전 판을 들고 있던 화면이 참석자 목록 전체를 보내 바뀐 참석자를 덮어쓰지 않게, 그 수정은 409를 받는다.
- 잠금 순서는 "명함 → 회의 → 참석자 줄"이다. 모두 같은 순서라 서로를 기다리다 멈추지 않는다.
    - 합치기·되돌리기·명함 삭제는 명함을 잠근 뒤 관련 회의 줄을 번호 순서로 잠그고 참석자 줄을 바꾼다.
    - 회의 저장·수정·삭제는 참석자 명함을 가볍게 잠근 뒤(`FOR KEY SHARE`, 지우기·합치기만 막는다) 회의 줄을 고친다.
    - 참석자 명함이 있는지도 잠근 채 확인한다. 합치는 사이 한쪽 명함이 지워졌으면 참석자 줄을 옮기지 않고 "명함 없음"(404)으로 끝낸다.
- 회의 저장은 요청 고유 번호를 받는다(선택, 앱은 늘 보낸다). 처리한 요청 표에 `create_meeting`으로 남기고, 회의를 지우면 사본을 비운다(같은 번호로 다시 오면 410).
- 주소: `POST /meetings`, `GET /meetings`(`?card_id=`로 그 명함이 참석한 회의만), `GET /meetings/{id}`, `PATCH /meetings/{id}`(버전 번호 필수, 보낸 칸만 바꿈, `attendee_ids`는 전체 교체), `DELETE /meetings/{id}`.
- 오류: 422 `invalid_meeting`·`attendee_not_found`, 404 `meeting_not_found`, 409 `meeting_changed`·`idempotency_conflict`, 410 `request_result_gone`.
- 인맥 관리는 회의 기록 모듈의 "내 회의 목록 읽기"(`list_mine`)로 회의 날짜와 참석자를 읽어 연락 횟수와 마지막 연락일을 센다. "그 명함과 한 가장 최근 회의 읽기"(`latest_with_card`)는 아직 쓰는 곳이 없다.

### my_cards: 내 전자명함 (구현됨)

**담당 모듈**: 교환 (`exchanges`). 마이그레이션 `exchanges/migrations/0014_exchanges.sql`

계정마다 하나. 명함 목록(`cards`)과 따로 둔다. 교환으로 상대에게 보내는 내용과 웹 명함은 여기서 공개한 칸만 쓴다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `user_id` | uuid | 예 | | PK. FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `name`, `company`, `department`, `title`, `email`, `address`, `website` | text | 예 | `''` | 명함과 같은 검사 규칙(명함 모듈의 공개 인터페이스 `check_fields`로 검사) |
| `phones` | text[] | 예 | `'{}'` | 전화번호 여러 개 |
| `career` | text | 예 | `''` | 주요 경력. 1000자까지 |
| `interests` | text | 예 | `''` | 관심사. 500자까지 |
| `public_fields` | text[] | 예 | `{name,company,title,photo}` | 공개할 칸 이름. 위 열 이름과 사진(`photo`)만 들어갈 수 있다(CHECK). 처음에는 이름, 회사, 직함, 사진만 |
| `link_token` | text | 예 | | 고유. 웹 명함 주소 값. 32자 이상(CHECK) |
| `version` | integer | 예 | `1` | 고칠 때마다 1씩 오른다. 다른 폰에서 먼저 고쳤는지 알아챈다 |
| `created_at`, `updated_at` | timestamptz | 예 | `now()` | |
| `photo_id` | text | 아니오 | | 사진을 올릴 때마다 바뀌는 번호. 사진이 없으면 NULL(`0017_my_card_photos.sql`에서 추가) |

- **웹 명함 주소 값**: `secrets.token_urlsafe(24)`로 만든 192비트 난수(32자). 주소는 `{서버 주소}/c/{주소 값}`이다.
    - 계획에서는 해시만 두려 했으나, 폰 여러 대에서 같은 QR을 보여 주려면 원문이 있어야 해서 원문을 둔다. 대신 [링크 새로 만들기]로 바로 바꿀 수 있다.
    - [링크 새로 만들기]를 누르면 주소 값을 바꾸고, 이전 주소는 바로 404가 된다.
- **공개 규칙**: 공개하지 않은 칸은 웹 명함, 미리보기, 교환 요청, 상대 명함 목록 어디에도 나가지 않는다. 이름이나 회사 중 하나는 값이 있고 공개돼 있어야 저장된다(상대 명함 목록에 저장될 수 있게).
- **메모와 사진**: 메모는 이 표에 없다(공개하지 않는다). 사진은 [my_card_photos](#my_card_photos-내-전자명함-사진-구현됨)에 따로 둔다.

### my_card_photos: 내 전자명함 사진 (구현됨)

**담당 모듈**: 교환 (`exchanges`). 마이그레이션 `exchanges/migrations/0017_my_card_photos.sql`

내 전자명함마다 사진 한 장(얼굴 사진이나 로고). 사진 파일 저장소(클라우드 스토리지)가 아직 없어 작은 그림을 DB에 둔다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `user_id` | uuid | 예 | | PK. FK `my_cards.user_id`. 전자명함을 지우면 함께 지움 |
| `photo_id` | text | 예 | | `my_cards.photo_id`와 같은 번호. 공개 여부를 확인한 명함 줄과 번호가 같을 때만 사진을 내보낸다(확인한 뒤 그사이 새로 올린 사진이 나가지 않게) |
| `jpeg` | bytea | 예 | | 서버가 다시 만든 정사각형 JPEG(한 변 512px 이하). 1바이트부터 512KB까지(CHECK) |
| `updated_at` | timestamptz | 예 | `now()` | |

- **올리기**: 앱이 정사각형 512px JPEG(200KB 안팎)로 줄여 `PUT /me/card/photo`로 올린다. 서버는 1MB까지 받는다.
    - 종류는 올린 사람이 알려 준 값이 아니라 실제 내용(파일 앞부분과 그림 읽기)으로 확인한다. JPEG, PNG, WebP만 받는다.
    - 서버가 방향 정보를 반영해 세우고, 가운데를 정사각형으로 잘라 새 JPEG로 다시 만든다. 이때 위치(GPS), 기기 정보 같은 메타데이터가 모두 빠진다.
    - 픽셀 수가 2500만을 넘는 그림은 풀기 전에 거절한다. 큰 JPEG는 줄여 읽고, 자르고 줄인 뒤에 색을 바꿔 메모리를 아낀다.
    - 사진은 버전 번호(`version`)를 올리지 않는다. 다른 폰에서 칸을 고치던 내용을 막지 않게 하려는 것이다.
- **공개 규칙**: `public_fields`에 `photo`가 있을 때만 다른 사람에게 보인다(웹 명함, 연락처 파일, 앱 미리보기, 받은 교환 요청). 비공개면 사진 주소는 "없음"과 같은 404로 답한다. 나에게는 공개 여부와 상관없이 보인다.
- **기본 공개인 이유**: 사진은 사용자가 직접 골라 올려야 생긴다. 올리는 것 자체가 보이려는 선택이라 이름, 회사, 직함처럼 기본 공개로 했다. 0017을 적용할 때 이미 있던 전자명함의 공개 칸에도 `photo`를 더했다(그때는 사진이 하나도 없어 보이는 내용은 바뀌지 않았다).
- **교환 승인 때 복사**: 사진을 공개해 두었으면 상대가 받은 명함에 사진 복사본이 들어간다([card_photos](#card_photos-명함-사진-구현됨)). 사진을 지우거나 바꾸거나 비공개로 돌리면, 다른 사람들이 받은 복사본도 모두 지운다.
- **계정 삭제**: 전자명함을 지울 때 사진도 함께 지운다. 다른 사람들이 받은 내 사진 복사본도 지운다.

### card_photos: 명함 사진 (구현됨)

**담당 모듈**: 명함 (`cards`). 마이그레이션 `cards/migrations/0018_card_photos.sql`

명함 한 장마다 사진 한 장(얼굴이나 로고). 교환으로 받은 명함에는 상대가 공개한 사진의 복사본이 들어가고, 사용자가 직접 고른 사진도 붙일 수 있다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `card_id` | text | 예 | | PK. 명함 번호. 외래 키는 없다(아래 "합치기" 참고) |
| `owner_id` | uuid | 예 | | FK `users.id`. 사용자를 지우면 함께 지움 |
| `photo_id` | text | 예 | | 사진을 붙일 때마다 바뀌는 번호. 명함 응답에 실어 보내고, 앱이 사진 캐시의 열쇠로 쓴다. 명함 응답에는 그림을 읽지 않고 번호만 조회해 싣는다 |
| `jpeg` | bytea | 예 | | 서버가 다시 만든 정사각형 JPEG(한 변 512px 이하). 1바이트부터 512KB까지(CHECK) |
| `source_user_id` | uuid | 아니오 | | 교환으로 받은 복사본이면 보낸 사람. FK `users.id`(사용자 줄을 지우면 함께 지움). 사용자가 직접 붙인 사진이면 NULL |
| `created_at` | timestamptz | 예 | `now()` | |

- **보이는 범위**: 명함 주인에게만 보인다(`GET /cards/{id}/photo`). 명함 표와 이어 지금 있는 명함의 사진만 내보낸다.
- **사진 번호 머리글**: 사진 응답에 실제로 보낸 사진의 번호를 `X-Photo-Id`(같은 값의 `ETag`)로 싣는다. 명함 정보를 받은 뒤 다른 기기에서 사진을 바꿨을 수 있어, 앱은 이 번호로 캐시에 넣는다.
- **올리기**: 내 전자명함 사진과 같은 검사와 다시 만들기를 한다(`PUT /cards/{id}/photo`, 1MB까지, JPEG·PNG·WebP를 실제 내용으로 확인, 메타데이터 제거). 처리 코드는 `shared/photo.py`를 함께 쓴다.
- **교환으로 받은 복사본**: 교환을 마칠 때(승인, 서로 요청) 상대가 그때 공개하고 있던 사진을 복사한다. 교환 순간의 사진이고, 새 사진으로 저절로 바뀌지 않는다(다시 교환하면 새로 받는다).
    - 보낸 사람이 ① 사진을 지우거나 ② 바꾸거나 ③ 비공개로 돌리거나 ④ 계정을 지우면, 그 사람에게서 받은 복사본을 모든 사용자의 명함에서 지운다. 명함 자체는 남는다.
    - 받은 명함의 사진을 사용자가 직접 바꿔 붙이면 `source_user_id`가 비어 사용자의 사진이 되고, 보낸 사람이 사진을 바꿔도 지우지 않는다.
- **합치기**: 두 경우로 나뉜다.
  - 남길 명함에 사진이 없고 지울 명함에 있으면, 사진을 남길 명함으로 옮긴다. 되돌리면 돌려보낸다.
  - 남길 명함에 사진이 있으면 그 사진을 쓰고, 지울 명함의 사진은 되돌리기 기한까지 그 명함 번호에 남겨 둔다. 되돌리면 같은 번호로 명함이 되살아나 사진도 다시 보인다.
- **정리**: 명함도 없고 되살릴 합친 기록도 없는 사진은 1시간마다 도는 합친 기록 정리 뒤에 지운다. 명함을 지우면 사진도 바로 지운다.
- **계정 삭제**: 그 사용자의 명함 사진을 모두 지운다. 다른 사람이 그 사용자에게서 받은 복사본은 교환 모듈이 지운다(정리 순서에서 교환이 명함보다 앞).
    - 교환 모듈은 먼저 그 사용자의 전자명함 줄을 잠그고 나서 복사본과 교환 요청을 지운다. 승인과 사진 바꾸기도 전자명함 줄을 먼저 잠그므로, 순서가 엇갈려 PostgreSQL이 교착 상태로 한쪽을 끊는 일이 없다.

### exchange_requests: 교환 요청 (구현됨)

**담당 모듈**: 교환 (`exchanges`). 마이그레이션 `exchanges/migrations/0014_exchanges.sql`

B가 A의 웹 명함(QR, 링크, NFC)을 보고 [교환 요청]을 누르면 생긴다. 요청이 곧 B의 승인이고, A가 승인하면 끝난다.

아래 그림은 교환 요청 하나가 거치는 상태다. 만료가 되는 경우는 둘이다.
- A가 7일 안에 승인도 거절도 하지 않을 때
- 승인 전에 B가 공개 범위를 줄여 요청 속 이름과 회사가 모두 빠질 때. 이때는 기한이 바로 끝나고, B는 지금 공개한 내용으로 다시 요청하면 된다.

![교환 요청의 상태 변화](images/overview/exchange-states.svg)

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK |
| `owner_id` | uuid | 예 | | 웹 명함 주인(A, 승인하는 사람). FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `requester_id` | uuid | 예 | | 요청한 사람(B). FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `requester_card` | jsonb | 예 | | 요청할 때의 B 공개 명함(공개 칸만) |
| `channel` | text | 예 | | CHECK: `qr`, `link`, `nfc` |
| `status` | text | 예 | `'pending'` | CHECK: `pending`(승인 기다림), `approved`(승인), `rejected`(거절). 기한이 지난 것은 저장하지 않고 읽을 때 "만료"로 계산한다 |
| `created_at` | timestamptz | 예 | | |
| `expires_at` | timestamptz | 예 | | 만든 때부터 7일 |
| `decided_at` | timestamptz | 아니오 | | 승인하거나 거절한 시각 |
| `owner_card_id`, `requester_card_id` | text | 아니오 | | 승인 뒤 A, B의 명함 목록에 생긴 상대 명함 번호. 명함 표를 가리키지 않는 값이다 |

| 색인과 제약 | 이유 |
|---|---|
| 고유 `(owner_id, requester_id) WHERE status = 'pending'` | 같은 두 사람 사이의 기다리는 요청은 하나만 |
| `(owner_id, created_at DESC)` | 받은 요청 목록 |
| `(requester_id, created_at DESC)` | 보낸 요청 목록, 한 시간 요청 수 제한 |
| `(expires_at)` | 오래된 요청 정리 |
| CHECK `owner_id <> requester_id` | 자기 자신과 교환 금지 |
| CHECK `pending`이면 `decided_at`이 비어 있고, 아니면 차 있음 | |
| CHECK `approved`면 두 명함 번호가 모두 있음 | 승인 결과를 다시 돌려주기 위해 |

- **같은 두 사람의 요청**: B가 다시 요청하면 새 줄을 만들지 않고 기다리는 요청의 내용(B 공개 명함), 방법, 기한(다시 7일)을 새로 한다. 기한이 지난 요청이면 같은 줄을 새 요청으로 바꾼다. 거절된 뒤에는 새 요청을 받는다.
- **동시에 온 요청**: 요청하는 사람의 `my_cards` 줄을 잠그고(`FOR UPDATE`) 처리한다. 고유 색인이 마지막 방어선이다.
- **요청 수 제한**: 한 사람이 한 시간에 30건까지(넘으면 429).
- **본 것을 승인**: 앱은 승인할 때 화면에서 본 요청의 기한(`expires_at`)을 함께 보낸다. 그사이 요청한 사람이 다시 요청해 기한(과 내용)이 바뀌었으면 409 `exchange_changed`로 답하고, 앱은 목록을 다시 불러온다.
- **계정 삭제 유예 중**: 계정 삭제를 요청한 사람의 웹 명함은 열리지 않고, 그 사람이 보낸 요청은 받은 요청 목록에서 빠지며 승인할 수도 없다.
- **승인**: 요청 줄을 잠근 뒤, 한 트랜잭션 안에서 ① 명함 모듈의 공개 인터페이스로 A 목록에 B 명함, B 목록에 A 명함을 저장 ② 인맥 관리 모듈의 공개 인터페이스로 양쪽 연락 기록(수단 `exchange`)을 남김 ③ 요청을 `approved`로 바꾼다. 이미 승인한 요청을 다시 승인하면 처음 결과를 돌려준다. 공개된 주요 경력과 관심사는 받은 명함의 메모로 붙는다.
- **기존 명함과 자동 합치기 없음**: 같은 사람 명함이 이미 있어도 새로 저장한다. 합치기는 사용자가 한다.
- **정리**: 기한이 지나고 30일이 더 지난 요청(승인·거절된 것 포함)은 1시간마다 지운다.
- **계정 삭제**: 내 전자명함과 내가 보내거나 받은 요청을 모두 지운다(교환 모듈의 `erase_owner`). 상대 명함 목록에 이미 저장된 내 명함은 상대 기록이라 남는다.

### usage_counters: 사용자별 사용량 (구현됨)

**담당 모듈**: 사용량 (`usage`). 마이그레이션 `usage/migrations/0010_usage.sql`

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `user_id` | uuid | 예 | | 기본 키(네 열 합침). FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `kind` | text | 예 | | 기본 키. CHECK: `scan`(촬영 인식), `summary`(회의 요약), `speech`(음성을 글로 바꾸기) |
| `period` | text | 예 | | 기본 키. CHECK: `day`, `month` |
| `period_start` | date | 예 | | 기본 키. 그날, 또는 그달 1일 (한국 시간 기준, 4절 5번) |
| `count` | integer | 예 | `0` | CHECK `count >= 0`. 촬영 인식은 횟수, 음성(`speech`)은 녹음 분(1분 미만도 1분) |

- **한도 확인과 차감**: 하루 줄과 한 달 줄을 짧은 트랜잭션 하나에서 "한도보다 작을 때만 1 올리기"로 차례로 올린다.
  - 한 달 줄이 한도에 걸리면 먼저 올린 하루 줄을 1 내린다.
  - 이어서 운영 예산 예약이 실패해도 두 줄을 1씩 내린다.
  - 한 달 사용량을 날짜 줄의 합으로 구하면, 자정 무렵 동시에 온 두 요청이 같은 합계를 읽고 둘 다 통과할 수 있어서 한 달 줄을 따로 둔다.
- 줄이 아직 없으면 0으로 만들면서 올린다. 한도가 0이면 처음부터 거절한다.

### daily_budget: 운영 전체 하루 예산 (구현됨)

**담당 모듈**: 사용량 (`usage`). 마이그레이션 `usage/migrations/0010_usage.sql`

| 열 | 타입 | 필수 | 기본값 | 설명 |
|---|---|---|---|---|
| `day` | date | 예 | | PK |
| `reserved_micro_usd` | bigint | 예 | `0` | 지금 진행 중인 AI 호출의 예상 최대 비용 합. CHECK 0 이상 |
| `spent_micro_usd` | bigint | 예 | `0` | 끝난 호출의 실제 비용 합. CHECK 0 이상 |

- **호출 전 예약**: AI를 부르기 전에 "확정 금액 + 예약액 + 이번 예상 최대 비용"이 상한 이하일 때만 예약액을 올린다. 끝나면 예약을 빼고 실제 비용을 더한다. 사후 집계만 하면 동시에 온 호출이 함께 상한을 넘는다.
- 응답이 끊겨 비용이 났는지 모르면 예상 최대 비용을 쓴 것으로 정산한다. 촬영 인식, 회의 요약, 음성을 글로 바꾸기를 모두 포함한다.
- 상한 금액은 표가 아니라 서버 설정(`NAMECARD_DAILY_BUDGET_USD`, 기본 2달러)에 둔다. 구글 계정을 여러 개 만들어 사용자별 한도를 피해도 요금이 끝없이 늘지 않게 막는 마지막 장치다.
- 회의 요약과 음성 변환의 호출 기록(촬영 인식 기록과 같은 표)은 4단계(음성 녹음 요약)에서 설계한다.

### relation_preferences: 인맥 관리 기본 설정 (구현됨)

**담당 모듈**: 인맥 관리 (`relations`). 표 구조 `relations/migrations/0013_relations.sql`

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `user_id` | uuid | 예 | | PK. FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `enabled` | boolean | 예 | `false` | 연락 알림을 켰는지 |
| `default_interval_days` | integer | 예 | `90` | 기본 알림 기간(일). CHECK 1–3650 |
| `enabled_on` | date | 아니오 | | 마지막으로 켠 날(한국 날짜). 껐다 다시 켜면 그날로 바뀐다 |
| `defaults_created` | boolean | 예 | `false` | 기본 분류 목록을 만들었는지. 사용자가 지운 기본 분류를 다시 만들지 않기 위해 둔다 |

- 사용자가 인맥 관리 화면(분류 목록이나 계산 자료)을 처음 열 때 줄을 만들고, 그때 기본 분류 목록도 한 번 만든다. 이 줄을 잠근 채 만들어서 동시에 열어도 한 번만 만든다.
- 줄이 없으면 꺼진 것으로 본다. 알림을 꺼도 연락 기록은 계속 쌓이고 "오래 연락 안 한 사람" 목록도 보인다.
- 알림 시각(기본 오전 9시)은 폰마다 다를 수 있어 서버가 아니라 폰에 둔다.

### relation_groups: 관계 분류 (구현됨)

**담당 모듈**: 인맥 관리 (`relations`)

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK. 서버가 만든다 |
| `owner_id` | uuid | 예 | | FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `parent_id` | uuid | 아니오 | | 비면 큰 분류, 있으면 세부 분류. 복합 FK `(owner_id, parent_id)` → `relation_groups(owner_id, id)`. 큰 분류를 지우면 세부 분류도 함께 지움 |
| `name` | text | 예 | | 1–40자. 앞뒤 공백과 겹친 공백은 서버가 정리한다 |
| `sort_order` | integer | 예 | `0` | 같은 단계 안의 순서. 새 분류는 맨 뒤 |
| `interval_days` | integer | 아니오 | | 분류별 알림 기간. 비면 위 단계(세부 분류는 큰 분류, 큰 분류는 기본 기간)를 따른다. CHECK 1–3650 |
| `notify` | text | 예 | `'follow'` | 분류별 알림 켜짐. CHECK `follow`(따름), `on`(켬), `off`(끔) |
| `created_at` | timestamptz | 예 | | |

| 색인과 제약 | 이유 |
|---|---|
| 고유 `(owner_id, id)` | 명함 연결과 세부 분류가 주인을 넣은 복합 외래 키로 가리키게 |
| 부분 고유 `(owner_id, name) WHERE parent_id IS NULL` | 큰 분류끼리 이름 중복 금지 |
| 부분 고유 `(owner_id, parent_id, name) WHERE parent_id IS NOT NULL` | 같은 큰 분류 안의 세부 분류끼리 이름 중복 금지. 다른 큰 분류 아래라면 같은 이름을 쓸 수 있다 |
| 저장 전 서버 검사: 부모가 큰 분류인지 | 두 단계까지만 허용. 한 줄짜리 CHECK로는 막을 수 없어 서버가 사용자 설정 줄을 잠근 채 확인한다 |
| 저장 전 서버 검사: 사용자당 200개, 명함 하나에 30개까지 | 화면과 계산 자료가 지나치게 커지지 않게 |

- 기본 목록: 동창(초등, 중등, 고등, 대학, 대학원), 거래처(구매, 판매, 협의), 친인척(친가, 외가, 처가, 시가), 파트너(회사, 모임). 처음 기획안에 있던 예시다.

### card_relations: 명함과 분류의 연결 (구현됨)

**담당 모듈**: 인맥 관리 (`relations`)

| 열 | 타입 | 필수 | 제약과 설명 |
|---|---|---|---|
| `owner_id` | uuid | 예 | 기본 키(세 열 합침) |
| `card_id` | text | 예 | 기본 키. 복합 FK `(owner_id, card_id)` → `cards(owner_id, id)`. 명함을 지우면 함께 지움 **[다른 모듈: 명함]** |
| `group_id` | uuid | 예 | 기본 키. 복합 FK `(owner_id, group_id)` → `relation_groups(owner_id, id)`. 분류를 지우면 함께 지움 |

- 한 명함에 여러 분류를 붙인다. 세 열을 합친 기본 키로 같은 연결이 두 번 들어가지 않는다.
- 분류별 명함 찾기용 색인 `(owner_id, group_id)`.

### contact_logs: 연락 기록 (구현됨)

**담당 모듈**: 인맥 관리 (`relations`)

명함에 등록한 사람과 연락한 일을 한 줄씩 남긴다. 회의는 이 표에 복사하지 않고 회의 기록에서 바로 센다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK. 폰이 만든 번호. 같은 번호를 다시 보내면 서버는 새로 만들지 않고 저장된 줄을 돌려준다 |
| `owner_id` | uuid | 예 | | 사용자. 명함 복합 외래 키로 주인이 맞는지도 확인된다 |
| `card_id` | text | 예 | | 연락한 사람의 명함. 복합 FK `(owner_id, card_id)` → `cards(owner_id, id)`. 명함을 지우면 함께 지움 **[다른 모듈: 명함]** |
| `contacted_on` | date | 예 | | 연락한 날. 시각은 두지 않는다(통화가 끝난 무렵을 짐작할 수 없게). 서버는 한국 날짜로 내일보다 뒤인 날을 거절한다(폰과 서버의 날짜 차이로 하루는 봐준다) |
| `channel` | text | 예 | | 연락 수단. CHECK `call`(전화), `sms`(문자), `email`(이메일), `kakao`(카카오톡), `meet`(만남), `other`(기타), `notice`(공지), `exchange`(명함 교환, `relations/migrations/0016_contact_log_exchange.sql`에서 추가) |
| `source` | text | 예 | | 어떻게 기록됐나. CHECK `button`(명함 화면의 연락 버튼), `manual`([연락함]과 알림 버튼), `notice`(공지에서 보냈다고 체크함), `exchange`(명함 교환이 끝남). 수단과 출처가 `exchange`면 둘 다 `exchange`여야 한다(CHECK) |
| `created_at` | timestamptz | 예 | | 서버가 받은 시각 |

| 색인과 제약 | 이유 |
|---|---|
| `(owner_id, card_id, contacted_on DESC)` | 명함마다 마지막 연락일과 최근 기록을 빨리 읽기 |
| CHECK 공지 수단과 공지 출처는 함께만 | 공지는 공지 화면에서만 남는다 |

- **마지막 연락일**: 공지를 뺀 연락 기록과, 날짜가 지난 회의(회의 시작 시각을 회의 시간대의 날짜로 바꾼 값) 중 가장 늦은 날. 그때마다 계산하고 따로 저장하지 않는다.
- **명함 화면 숫자**: 마지막 연락일, 날짜가 지난 회의 수, 최근 3개월(91일)과 12개월(365일)의 수단별 횟수(회의 포함), 공지 횟수. 앱 밖의 연락은 사용자가 남긴 것만 센다.
- **취소**: 앱 버튼으로 다른 앱을 열었다 돌아오면 기록하고 [취소]를 보여 준다. 누르면 그 줄을 지운다(취소 표시 열은 없다).
- **처리한 요청 표를 쓰지 않는 이유**: 기록 번호를 폰이 만들어 기본 키로 쓰므로, 같은 요청을 다시 보내도 줄이 하나만 남는다. 지운 뒤 같은 번호가 다시 오면 다시 생기는데, 폰은 응답을 받은 요청을 다시 보내지 않는다.

### relation_settings: 사람별 알림 설정 (구현됨)

**담당 모듈**: 인맥 관리 (`relations`)

기본값과 다르게 정한 명함만 줄이 있다. 모두 기본값(따름, 기간 없음, 쉼 없음)으로 돌리면 줄을 지운다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `owner_id` | uuid | 예 | | 기본 키(두 열 합침) |
| `card_id` | text | 예 | | 기본 키. 복합 FK `(owner_id, card_id)` → `cards(owner_id, id)`. 명함을 지우면 함께 지움 **[다른 모듈: 명함]** |
| `interval_days` | integer | 아니오 | | 이 사람만의 알림 기간(일). 비면 분류와 기본값을 따른다. CHECK 1–3650 |
| `notify` | text | 예 | `'follow'` | CHECK `follow`(따름), `on`(분류가 꺼져 있어도 알림), `off`(끔) |
| `snooze_until` | date | 아니오 | | [1주 뒤 다시]를 누르면 7일 뒤 날짜. 이 날까지 알리지 않는다 |

**명함 합치기와 되돌리기**
- 지울 명함의 연락 기록을 남길 명함으로 옮긴다.
- 분류는 두 명함의 분류를 합친다.
- 사람별 설정은 남길 명함에 있으면 그대로 두고, 없으면 지울 명함의 설정을 가져온다.
- 옮긴 기록 번호, 지울 명함의 원래 분류, 새로 붙인 분류, 지울 명함의 설정을 합친 기록(`card_merges.moved_links`)에 `"module": "relations"`로 남긴다. 되돌리면 이것으로 원래대로 돌린다. 그사이 지운 분류는 되살리지 않는다.

**알림 대상 계산** (폰이 하루 한 번, 폰 안에서 한다)
- 서버는 계산 자료(`GET /relations/digest`)만 준다: 오늘(한국 날짜), 기본 설정, 분류 목록과 분류별 설정, 명함마다 이름, 회사, 등록일, 붙은 분류, 마지막 연락일, 사람별 설정.
- 기준일 = ① 마지막 연락일 ② 마지막으로 켠 날 ③ 명함 등록일 중 가장 늦은 날. 켜자마자 알림이 쏟아지지 않는다.
- 기간 = 사람별 기간 > 켜진 분류의 기간 중 가장 짧은 것 > 기본 기간. 세부 분류에 기간이 없으면 큰 분류의 기간을 쓴다.
- 알림 여부(위가 먼저): 전체 알림 꺼짐 > 쉼 날짜까지 > 사람별 끔 > 사람별 켬 > 따름이면 붙은 분류 중 하나라도 켜짐 > 붙은 분류가 모두 꺼짐. 세부 분류에 설정이 없으면 큰 분류를, 분류가 없으면 기본값(켬)을 따른다.
- "오래 연락 안 한 사람" 목록은 기간을 넘긴 사람 모두를 보이고, 알림을 끈 사람과 쉬는 사람은 표시만 다르게 한다. 전체 알림을 꺼도 목록은 보인다.

## 3. 설계 원칙

- **시각**: 모두 `timestamptz`, 서버의 데이터베이스 연결 시간대는 UTC로 고정한다. 화면에 보일 때만 사용자 시간대로 바꾼다. 날짜 단위 한도는 따로 정한 시간대로 날짜를 자른다.
- **기본 키**: 지금 명함 번호는 서버가 만든 무작위 UUID를 32글자로 적은 문자열이다. 순서대로 늘어나는 번호와 달리 남의 번호를 짐작할 수 없다. 앱이 만드는 UUID는 명함 번호가 아니라 등록 요청 고유 번호다. 계획 표는 `uuid` 타입으로 적었다 (4절 2번).
- **사용자 격리**: 사용자 데이터를 담는 표에는 주인 열이 있다. 지금 명함은 번호로 줄을 찾은 뒤 응용 계층이 주인을 확인하고, 남의 명함이면 "없음"(404)으로 답해 있는지조차 알려 주지 않는다. 계획: ① 사용자 표는 자기 줄만 ② 교환은 두 참가자만 ③ 웹 명함 페이지는 지금 유효한 웹 명함 주소 값이 있을 때만 볼 수 있고 공개한 칸만 보인다(구현됨). 여러 표를 잇는 곳은 주인을 넣은 복합 외래 키로 데이터베이스에서도 막는다.
- **동시 수정 감지**: 명함과 회의 기록에 버전 번호를 둔다. 읽을 때의 버전 번호가 그대로일 때만 고치고, 아니면 충돌(409)로 알린다.
- **삭제**: 사용자를 지우면 그 사용자의 모든 줄이 연쇄 삭제(`ON DELETE CASCADE`)되게 외래 키를 건다.
  - 지우는 범위는 명함, 회의 기록, 인식 기록, 교환, 사용량, 관계 분류, 연락 기록과 알림 설정이다.
  - 처리한 요청은 외래 키가 없어 명함·회의 모듈의 삭제 함수가 따로 지운다.
  - 계정 삭제(`DELETE /me`)는 연쇄 삭제에만 기대지 않고 모듈마다 자기 표를 직접 지운다(구현됨, 흐름은 [흐름도 1번](flows.md#시스템-흐름-계정-삭제)). 데이터베이스 밖에 있는 것(임시 파일, 외부 AI·음성 서비스 쪽 보관분)은 연쇄 삭제가 닿지 않으므로 서비스별로 따로 처리한다.
  - 기기 캘린더에 쓴 사본과 상대가 이미 저장한 명함은 지울 수 없다.
- **개인정보 최소 보관**: 명함 사진 원본과 녹음 파일은 서버에 남기지 않는 안을 기준으로 했다. 웹 명함 주소 값은 폰 여러 대에서 같은 QR을 보이려고 원문을 둔다(바로 바꿀 수 있다). 서버 기록(로그)에는 접속 주소의 비밀번호, 웹 명함 주소 원문, 개인정보를 남기지 않는다.
- **구조 변경**: 담당 모듈의 `migrations/` 폴더에 번호 붙은 SQL 파일(예: `meetings/migrations/0014_meeting_notes.sql`. 번호는 모든 모듈을 통틀어 다음 번호를 쓴다)을 추가하고 적용한다.
    - 실행기는 모든 모듈의 파일을 모아 번호 순서대로 적용하므로, 번호는 모든 모듈을 통틀어 겹치지 않게 한다.
    - 적용 명령은 `server` 폴더에서 `uv run python -m namecard_server.shared.migrate`이고, `NAMECARD_DATABASE_URL`이 설정돼 있어야 한다. 이 주소가 없으면 개발과 시험 환경에서는 메모리 저장소를 쓰고(서버를 끄면 내용이 사라짐), 운영 환경(`NAMECARD_ENVIRONMENT=production`)에서는 서버가 켜지지 않는다.
    - 이미 적용한 파일은 고치지 않는다.

## 4. 정해야 할 것

| 번호 | 정할 것 | 선택지 | 추천 |
|---|---|---|---|
| 1 | 명함 주인을 글자에서 사용자 표 외래 키로 바꾸는 방법 | ① 기존 주인 값마다 사용자 줄을 만들고 외래 키를 건다<br>② 개발 데이터를 지우고 새 구조로 시작한다 | **정함: ②**. 시험 사용자 값은 구글 계정과 이어지지 않아 옮겨도 쓸모가 없다. `0004_cards_owner_users.sql`로 바꿨다. 이 파일은 데이터를 지우지 않고, 명함·메모·처리 기록 표가 모두 비어 있어야 적용된다(하나라도 있으면 멈춤) |
| 2 | 기본 키 타입 | ① 지금처럼 32글자 문자열<br>② PostgreSQL `uuid` 타입 | 새 사용자 표와 그 번호를 가리키는 열은 ②. 값 하나가 16바이트로 32글자 문자열보다 작고 형식이 자동으로 검사된다. 명함 번호까지 바꾸면 API 주소와 앱이 보는 번호 모양(하이픈)이 달라지므로, 명함 번호는 그 영향을 보고 따로 정한다 |
| 3 | 기기 캘린더 일정 번호를 둘 곳 | ① 폰 안 저장소<br>② 서버 표 | **정함: ①**. 일정 번호는 그 폰에서만 뜻이 있다.<br>앱의 폰 안 저장소(SharedPreferences)에 회의 번호, 고른 캘린더, 일정 번호, 요약 포함 여부를 둔다.<br>회의 번호는 계정마다 다른 uuid라 계정 이름은 따로 두지 않았다.<br>앱을 다시 깔거나 다른 폰에서 열면 연결이 없으므로, 그 폰에서는 "캘린더에도 쓰기"를 다시 켜야 일정이 생긴다(이미 쓴 일정과 겹칠 수 있다) |
| 4 | 명함 사진 원본 보관 | ① 인식 뒤 서버에서 버림<br>② 일정 기간 보관 | ①. 운영자 서버의 장기 보관 위험과 비용을 줄인다. 외부 AI 서비스 쪽 보관 기간은 별개로 확인한다. 인식 품질 분석이 필요하면 동의한 사진만 따로 모은다 |
| 5 | 한도의 "하루"를 나누는 시간대 | ① UTC<br>② 한국 시간 | ②, 사용자 한도와 운영 예산 모두. 한국 사용자 대상이라 하나로 맞추면 단순하다. 자정을 넘긴 호출은 예약한 날로 정산한다 |
| 6 | 처리한 요청 기록 보관 기간 | ① 무기한 (지금)<br>② 일정 기간 뒤 삭제 | ②. 다만 기간은 앱의 최대 재시도 기간을 먼저 정한 뒤 그보다 길게 잡는다. 기록이 지워진 뒤 같은 번호가 오면 명함이 한 장 더 생기기 때문이다. 정리 작업을 넣을 때 `created_at` 색인을 함께 검토한다 |
| 7 | 계정 삭제 시점 | ① 요청 즉시 완전 삭제<br>② 유예 기간 뒤 삭제 | **정함: ②, 유예 기간 30일.** ① 요청하면 로그인 토큰을 모두 끊고 새 로그인을 막는다<br>② 같은 구글 계정으로 로그인하면 앱이 되살릴지 묻는다<br>③ 30일이 지나면 1시간마다 도는 정리 작업이 지운다. 한 계정이 실패해도 다음 계정을 계속 지우고, 실패한 계정은 다음 주기에 다시 지운다<br>④ 지울 때 최소 기록을 `deleted_accounts`에 1년 둔다 |
| 8 | 처리한 요청 표를 다른 모듈도 쓰게 할 때 | ① 요청 종류 열을 두고 한 표를 같이 쓴다<br>② 모듈마다 표를 따로 둔다 | ①. 요청 종류 열은 메모 추가를 붙이면서 이미 넣었다. 지금은 기본 키가 (주인, 요청 고유 번호)라서 종류가 달라도 같은 번호면 409로 거절한다. 다른 모듈이 쓰기 시작할 때 기본 키에 종류를 넣을지 다시 본다 |
| 9 | 서버 로그인 정보의 저장 | ① 서버에 저장하지 않는 서명 토큰<br>② 서버 표에 저장하는 로그인 기록 | **정함: ②**. 로그아웃과 계정 삭제 때 바로 무효로 할 수 있다. `login_sessions` 표로 구현했다 |
| 10 | 명함 합치기 되돌리기 | ① 되돌리기 없음 (예전 정보 메모만 남김)<br>② 일정 기간(예: 30일) 안에만 되돌리기<br>③ 기한 없이 되돌리기 | **정함: ②, 기간은 30일.** 후보를 사람이 고르지만, 이름과 회사가 같은 다른 사람을 합치는 실수는 생길 수 있다. 기한 없이 두면 지운 명함의 사본(남의 개인정보)이 계속 남는다 |
| 11 | 합칠 때 고르지 않은 예전 값(예전 회사, 예전 직함, 예전 이메일) | ① 남긴 명함에 "예전 정보" 메모 하나로 남김<br>② 따로 "예전 명함" 표를 만들어 남김<br>③ 남기지 않음 | **정함: ①.** 메모는 이미 화면, 고치기, 지우기가 있어 새 화면이 필요 없다. 명함 검색(아직 없음)이 메모까지 찾게 만들면 예전 회사로도 찾을 수 있다. 메모 출처는 `merged`로 구분한다 |
| 12 | 합친 뒤 메모가 50개를 넘을 때 | ① 합치기를 거절하고 지울 메모를 고르게 함<br>② 합칠 때만 상한을 넘게 허용<br>③ 상한을 올림 | **정함: ①.** 상한을 지키는 규칙을 하나로 유지한다. 한 사람에게 메모가 50개 넘게 붙는 일이 드물다는 것은 추측이라, 실제 사용에서 자주 걸리면 다시 본다 |
| 13 | 연락 기록을 둘 곳 | ① 서버에 날짜, 수단, 출처만 저장<br>② 폰에만 저장<br>③ 서버에는 명함별 마지막 연락일 하나만 저장 | **정함: ①.** 이유는 표 아래 13번 |
| 14 | 마지막 연락일을 구하는 방법 | ① 연락 기록 표에서 그때마다 가장 최근 날짜를 계산<br>② 명함마다 마지막 연락일을 따로 저장 | **정함: ①.** 색인 `(owner_id, card_id, contacted_on DESC)`로 빠르게 구할 수 있다. ②는 취소·회의 삭제·합치기 때마다 값을 다시 맞춰야 해서 어긋나기 쉽다. 명함이 아주 많은 사용자에서 느리다고 잰 뒤에만 ②를 더한다 |
| 15 | 알림 대상 | ① 모든 명함이 기본 대상, 사람별로 끄기. 기록이 없는 사람은 기능을 켠 날부터 셈<br>② 사용자가 "관리 대상"으로 고른 사람만 | **정함: ①.** 이유는 표 아래 15번 |
| 16 | 통화 상대가 등록된 사람인지 대조하는 곳 | ① 폰 안: 명함 전화번호 목록을 폰에 두고 대조, 맞을 때만 서버에 기록<br>② 서버: 모든 통화 번호를 서버로 보내 대조 | **정함: ①.** 이유와 세부는 표 아래 16번 |
| 17 | (실험 뒤 정함) 실험에서 특정 통화가 연결됐다가 끝난 것을 믿을 만하게 알 수 없을 때 | ① 통화 뒤 "김OO님과 통화하셨나요? [기록]" 알림. 누를 때만 기록<br>② 연결 여부와 상관없이 기록하고 [취소]로 지우게 함<br>③ 통화 자동 기록을 빼고 [연락함]만 씀 | ①. 받지 않은 전화까지 기록되면 알림이 엉뚱하게 꺼진다. 알림 하나라 앱을 열 필요는 없다. 다만 사용자가 원한 "묻지 않는 자동 기록"과 달라지므로 실험 결과를 보고 사용자와 다시 정한다 |

**13번 연락 기록을 둘 곳: 서버에 날짜, 수단, 출처만 저장한 이유**
- 폰을 바꾸거나 앱을 다시 깔아도 기록이 남아야 알림이 엉뚱하게 뜨지 않는다.
- 폰 여러 대에서도 같은 결과가 나온다.
- 회의·교환·합치기와 한 트랜잭션으로 묶기도 쉽다.
- 대신 통화 상대 번호, 통화 시각, 통화 길이는 서버에 보내지 않아 민감한 정보를 줄인다.
- ③은 취소했을 때 그 전 날짜로 되돌릴 수 없다.

**15번 알림 대상: 모든 명함을 기본 대상으로 한 이유**
- 사용자가 원한 것이 "등록된 사람들"에게 알림이다.
- 기준일에 켠 날을 넣어 켜자마자 수백 명 알림이 쏟아지지 않는다.
- 알림은 하루 한 번 하나로 묶는다.
- 알림이 많다고 느끼면 사람별 끄기와 기간 늘리기로 줄인다.

**16번 통화 상대 대조: 폰 안에서 대조하는 이유와 세부**
- 등록하지 않은 사람과의 통화 번호까지 서버로 보내면 안 된다.
- 폰에는 대조용으로 정규화한 번호와 명함 번호만 두고, 명함 목록을 받을 때 함께 갱신한다.
- 지금 앱은 명함을 폰에 저장하지 않으므로 이 목록 보관이 새로 생긴다.
- 한 번호가 명함 여러 장에 있으면 자동으로 기록하지 않는다.
- 목록에는 받은 시각을 두고, 계정별로 나눠 두며, 로그아웃하면 지우고, 기기 백업에서 뺀다.

## 5. 다른 문서와의 관계

- 전체 구조의 [데이터 모델](architecture.md#데이터-모델) 절은 이 문서로 안내만 한다. 모듈별로 고칠 코드와 문서는 [작업별 코드와 문서 위치](README.md)에 있다.
- 명함 항목 검사 규칙의 원본은 서버 코드(`server/src/namecard_server/cards/domain.py`)다.
