# 데이터베이스 설계

서버는 PostgreSQL 하나에 모든 데이터의 원본을 둔다. 고른 이유는 [006](decisions/006-database.md)에 있다.

- **구현됨**: 지금 실제 데이터베이스에 있는 표. 업무용 표 세 개(`cards`, `card_notes`, `processed_requests`)는 `server/src/namecard_server/cards/migrations/`의 `0001_cards.sql`, `0002_card_notes.sql`과 같다. 계정 표 세 개(`users`, `login_identities`, `login_sessions`)는 `accounts/migrations/0003_accounts.sql`과 같다. 명함 주인을 사용자 번호로 바꾼 것은 `cards/migrations/0004_cards_owner_users.sql`이다. 관리용 표 하나(`schema_migrations`)는 구조 변경 실행기(`shared/migrate.py`)가 직접 만든다. 처리한 요청 표는 주인이 공통이지만, 명함 기능과 함께 만들어져 지금은 명함 모듈의 첫 SQL 파일에 들어 있다.
- **계획**: 기획과 결정 기록을 바탕으로 이번에 설계한 표와 열. 만들 때 바뀔 수 있다.

## 1. 관계도 (ERD)

그림 읽는 법: 실선은 부모의 번호가 자식의 기본 키 안에 들어가는 관계, 점선은 자식이 자기 번호를 따로 가진 관계다. `||`는 정확히 하나, `o|`는 없거나 하나, `o{`는 없거나 여러 개다.

### 지금 있는 표

주요 열만 그렸다. 명함 주인은 사용자 표를 가리키고, 사용자를 지우면 명함과 메모가 함께 지워진다. 처리한 요청 표는 사용자 번호를 들고 있지만 외래 키는 없어서 선이 없다.

```mermaid
erDiagram
    users ||..o{ login_identities : "로그인 수단 여러 개"
    users ||..o{ login_sessions : "서버 로그인 기록"
    users ||..o{ cards : "명함 여러 장"
    cards ||..o{ card_notes : "메모 여러 개"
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
        integer version "판 번호"
        timestamptz created_at
    }
    card_notes {
        text id PK "메모 번호"
        text card_id FK "명함 번호"
        uuid owner_id FK "명함 주인과 같아야 함"
        text text "메모 내용"
        text source "펜 글씨 또는 직접 입력"
        integer version "메모 판 번호"
    }
    processed_requests {
        uuid owner_id PK "주인 (외래 키 없음)"
        text idempotency_key PK "요청 고유 번호"
        text kind "명함 등록 또는 메모 추가"
        jsonb request "정리한 요청 사본"
        jsonb response "처음 돌려준 결과 사본"
    }
```

처리한 요청 표는 일부러 다른 표와 연결하지 않았다. 처리한 요청 표는 처음 돌려준 결과의 **사본**을 들고 있어서, 명함이나 메모를 나중에 고치거나 지워도 같은 요청에는 같은 답을 돌려준다.

### 전체 계획

```mermaid
erDiagram
    users ||..o{ login_identities : "로그인 수단 여러 개"
    users ||..o{ login_sessions : "서버 로그인 기록"
    users ||..o{ cards : "명함 여러 장"
    cards ||..o{ card_notes : "메모 여러 개"
    users ||..o{ card_scans : "촬영 인식 기록"
    users ||..o{ meetings : "회의 기록"
    users ||--o{ usage_counters : "사용량"
    users ||..o{ exchanges : "보낸 교환"
    users |o..o{ exchanges : "받은 교환"
    cards |o..o{ card_scans : "인식 뒤 저장한 명함"
    cards ||..o{ exchanges : "보낸 사람의 내 명함"
    cards |o..o{ exchanges : "받는 사람의 내 명함"
    meetings ||--o{ meeting_attendees : "참석자"
    cards ||--o{ meeting_attendees : "참석한 회의"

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
    card_scans {
        uuid id PK
        uuid owner_id FK
        text card_id FK "인식 뒤 저장한 명함"
        text status
        integer cost_micro_usd "1건 실제 비용"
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
    exchanges {
        uuid id PK
        bytea token_hash "교환 주소 값의 해시"
        uuid sender_id FK
        text sender_card_id FK
        uuid receiver_id FK "확정한 상대"
        text receiver_card_id FK
        text status
        timestamptz expires_at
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
    processed_requests {
        uuid owner_id PK
        text idempotency_key PK
    }
```

운영 전체 하루 예산(`daily_budget`)과 처리한 요청(`processed_requests`)은 사용자 표에 연결하지 않는다. 이유는 아래 1.1절에 있다.

### 1.1 표와 주인 모듈

서버 코드는 기능 모듈로 나눈다 ([008](decisions/008-code-structure.md)). 표마다 주인 모듈이 하나 있고, 다른 모듈은 그 표를 직접 읽거나 쓰지 않고 주인 모듈의 공개 창구를 부른다.

| 주인 모듈 | 표 | 다른 모듈을 가리키는 외래 키 | 이 모듈을 떼어 낼 때 영향 |
|---|---|---|---|
| 계정 | ① `users`<br>② `login_identities`<br>③ `login_sessions` | 없음 | 다른 모든 모듈이 `users`를 가리킨다. 떼어 내면 모든 모듈의 사용자 외래 키를 사용자 번호 값으로만 두는 방식으로 바꿔야 한다 |
| 명함 | ① `cards`<br>② `card_notes`<br>③ `card_scans` | `owner_id` → 계정 | 회의 참석자와 교환이 `cards`를 가리킨다. 떼어 내면 두 모듈이 명함 번호만 들고 명함 모듈 창구로 내용을 받아야 한다 |
| 회의 기록 | ① `meetings`<br>② `meeting_attendees` | ① `owner_id` → 계정<br>② `card_id` → 명함 | 명함 삭제 시 참석자 줄이 연쇄로 지워지던 것을 명함 삭제 알림으로 바꿔야 한다 |
| 교환 | `exchanges` | ① `sender_id`, `receiver_id` → 계정<br>② `sender_card_id`, `receiver_card_id` → 명함 | 완료 시 명함 복사는 이미 명함 창구로 하므로 영향이 작다. 명함 외래 키만 번호 값으로 바꾼다 |
| 사용량 | ① `usage_counters`<br>② `daily_budget` | `user_id` → 계정 | 사용자 외래 키 하나만 바꾸면 된다. 가장 떼어 내기 쉽다 |
| 공통 | ① `processed_requests`<br>② `schema_migrations` | 없음 | 해당 없음 |

**처리한 요청 표를 공통에 두는 이유**
- 같은 요청을 두 번 처리하지 않는 장치는 명함 등록만이 아니라 회의 기록 저장, 교환 요청에도 필요하다. 모듈마다 같은 표를 따로 만들면 같은 동시성 처리를 다섯 번 짜게 된다.
- 이 표는 다른 표를 가리키지 않고 결과 사본(JSON)만 들고 있어서, 어느 기능 모듈에도 묶이지 않는다.
- 공통은 기능 모듈에 기대면 안 되므로 `users`에 외래 키를 걸지 않는다. 계정을 지울 때는 계정 모듈이 공통 창구로 그 사용자의 기록을 지운다.
- 요청 종류 열(`kind`)과 일반 이름의 사본 열(`request`, `response`)을 이미 두었다. 지금은 명함 등록과 메모 추가가 같이 쓴다 (4절 8번).

**마이그레이션 기록 표를 공통에 두는 이유**
- 구조 변경 파일은 모듈과 상관없이 번호 하나로 순서를 매긴다. 모듈 사이 외래 키가 있어서, 예를 들어 회의 참석자 표는 명함 표보다 나중에 만들어야 한다. 순서가 하나여야 이 관계를 지킬 수 있다.
- 실행기(`shared/migrate.py`)도 모든 모듈이 같이 쓰는 데이터베이스 연결 도구라 공통에 속한다.

**모듈 사이 연쇄 삭제**: 사용자를 지우면 데이터베이스가 모든 모듈의 줄을 연쇄로 지운다. 데이터베이스 안에서 일어나는 일이라 "다른 모듈의 표를 직접 쓰지 않는다"는 코드 규칙의 예외로 둔다. 모듈을 떼어 낼 때 위 표의 영향대로 다시 다룬다.

## 2. 표별 구조

표기: **PK** 기본 키, **FK** 외래 키(다른 표의 줄을 가리킴). **[다른 모듈: …]**은 다른 모듈의 표를 가리키는 외래 키다. 열이 둘 이상인 기본 키는 "기본 키(두 열 합침)"처럼 적는다.

### cards: 명함 (구현됨)

**주인 모듈**: 명함 (`cards`)

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | text | 예 | | PK. 서버가 만드는 무작위 번호(UUID를 32글자로 적은 것) |
| `owner_id` | uuid | 예 | | 주인. FK `users.id`, 사용자를 지우면 함께 지움 **[다른 모듈: 계정]** |
| `name`, `company`, `department`, `title` | text | 예 | `''` | 각 100자까지 |
| `phones` | text[] | 예 | `'{}'` | 10개까지, 번호 하나에 30자까지 |
| `email` | text | 예 | `''` | 254자까지 |
| `address`, `website` | text | 예 | `''` | 각 300자까지 |
| `created_at`, `updated_at` | timestamptz | 예 | | |
| `version` | integer | 예 | `1` | 판 번호. CHECK `version >= 1`. 고칠 때마다 1 오른다 |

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
| 이름·회사·메모 글자 검색 색인 (`pg_trgm`) | 명함이 많아져 검색이 느려지면 잰 뒤에 붙인다. 짧은 한글 검색어에서 효과가 있는지 따로 확인한다 |

### card_notes: 명함 메모 (구현됨)

**주인 모듈**: 명함 (`cards`)

명함 하나에 메모를 여러 개 붙인다. 촬영 인식이 읽은 펜 글씨도, 사용자가 직접 쓴 메모도 이 표에 한 줄씩 들어간다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | text | 예 | | PK. 서버가 만드는 무작위 번호 |
| `card_id` | text | 예 | | 붙은 명함 |
| `owner_id` | uuid | 예 | | 명함 주인. FK `(owner_id, card_id)` → `cards (owner_id, id)`, 명함을 지우면 함께 지움 |
| `text` | text | 예 | | 1자부터 2000자까지 (CHECK) |
| `source` | text | 예 | | CHECK: `handwriting`(펜 글씨, 촬영 인식), `typed`(직접 입력) |
| `created_at`, `updated_at` | timestamptz | 예 | | 고친 적이 있으면 두 값이 다르다 |
| `version` | integer | 예 | `1` | 메모 판 번호. 메모를 고칠 때마다 1 오른다 |

| 색인 | 이유 |
|---|---|
| `(card_id, created_at, id)` | 명함 하나의 메모를 만든 순서로 읽기 |
| `(owner_id)` | 내 명함 목록을 읽을 때 내 메모를 한 번에 읽기 |

- 외래 키에 주인을 함께 넣어서, 남의 명함에 메모가 붙을 수 없다.
- 명함 하나에 메모는 50개까지다. 개수 확인과 저장을 한 번에 해서, 동시에 온 추가가 상한을 넘지 않는다.
- 메모를 추가하거나 고쳐도 명함의 판 번호는 오르지 않는다. 명함 항목 수정과 메모 편집이 서로 충돌하지 않게 하기 위해서다.
- 촬영 인식(계획)은 펜 글씨를 새 `handwriting` 메모로 붙이고, 있던 메모를 덮어쓰지 않는다.
- 메모는 개인 기록이라 교환할 때 내보내지 않는다.

### processed_requests: 처리한 요청 (구현됨)

**주인 모듈**: 공통 (이유는 1.1절)

앱이 응답을 못 받아 같은 요청을 다시 보내도 명함이나 메모가 하나만 생기게 한다. 지금은 명함 등록과 메모 추가가 쓴다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `owner_id` | uuid | 예 | | 기본 키(두 열 합침). 사용자 번호지만 외래 키는 없다 |
| `idempotency_key` | text | 예 | | 기본 키(두 열 합침). 앱이 요청마다 만드는 요청 고유 번호 |
| `kind` | text | 예 | | 요청 종류. CHECK: `register_card`(명함 등록), `add_note`(메모 추가) |
| `request` | jsonb | 예 | | 정리·검사를 마친 요청 사본. 같은 번호로 다른 요청이 오면 409로 거절하는 데 쓴다 |
| `response` | jsonb | 예 | | 처음 돌려준 결과(명함이나 메모)의 사본 |
| `created_at` | timestamptz | 예 | `now()` | 오래된 기록을 지울 때 기준 |

- 요청 고유 번호는 API에서 선택 사항이다. 번호를 보낸 요청만 기록한다. 지금 앱은 늘 보낸다.
- 기본 키에 요청 종류는 들어 있지 않다. 같은 번호로 종류가 다른 요청이 오면 "다른 요청"으로 보고 409로 거절한다.
- PostgreSQL 저장소에서는 명함이나 메모 저장과 이 기록 저장을 한 트랜잭션으로 묶어, 하나만 남는 일이 없다.
- 기본 키에 주인을 넣어서, 다른 사용자가 같은 요청 번호를 써도 섞이지 않는다.
- `owner_id`는 0004에서 `uuid`로 맞췄다. 이 표는 공통 모듈 소유라 계정 모듈에 기대지 않도록 외래 키를 걸지 않았다.
- 계정을 지울 때는 계정 모듈이 공통 모듈 창구로 그 사용자의 기록을 지운다. 계정 삭제 기능과 함께 만들 예정이고 아직 없다.

### schema_migrations: 적용한 구조 변경 기록 (구현됨, 관리용)

**주인 모듈**: 공통

| 열 | 타입 | 필수 | 기본값 | 설명 |
|---|---|---|---|---|
| `name` | text | 예 | | PK. 적용한 SQL 파일 이름 (예: `0001_cards.sql`) |
| `applied_at` | timestamptz | 예 | `now()` | 적용 시각 |

### users: 사용자 (구현됨)

**주인 모듈**: 계정 (`accounts`)

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK |
| `display_name` | text | 예 | `''` | 앱에 보일 이름. CHECK 100자 이하 |
| `created_at` | timestamptz | 예 | `now()` | 가입 시각 |
| `deletion_requested_at` | timestamptz | 아니오 | | 계정 삭제 요청 시각. 비어 있으면 정상 계정. 값이 있으면 로그인과 토큰 확인을 막는다(403). 삭제 절차 자체는 아직 없다 |

- 이메일은 여기 두지 않는다. 로그인 판단은 로그인 수단 표의 서비스 사용자 번호로만 한다.
- 로그인 흐름: 앱이 구글 ID 토큰을 보냄 → 서버가 검증하고 그 안의 사용자 고유 번호(`sub`)로 로그인 수단 표에서 사용자를 찾음(없으면 가입) → 서버가 로그인 토큰을 발급하고 해시를 `login_sessions`에 저장 → 이후 요청은 그 토큰으로 사용자 번호를 얻는다. 같은 구글 계정으로 동시에 처음 로그인해도 사용자는 한 명만 생긴다.

### login_identities: 로그인 수단 (구현됨)

**주인 모듈**: 계정 (`accounts`)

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

**주인 모듈**: 계정 (`accounts`)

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

### card_scans: 촬영 인식 기록 (계획)

**주인 모듈**: 명함 (`cards`)

명함 사진을 AI로 읽은 한 번의 시도. 실패해도 남긴다. 모델 비교와 비용 측정에 쓴다.

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK |
| `owner_id` | uuid | 예 | | FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `card_id` | text | 아니오 | | 사용자가 결과를 확인해 저장하면 채움. 복합 FK `(owner_id, card_id)` → `cards(owner_id, id)`로 남의 명함을 가리키지 못하게 한다. 명함을 지우면 `card_id`만 비운다 |
| `status` | text | 예 | `'pending'` | CHECK: `pending`(처리 중), `done`(성공), `failed`(실패), `refused`(모델이 응답 거절), `truncated`(응답 길이 초과) |
| `model` | text | 예 | | 사용한 모델 이름 |
| `input_tokens`, `output_tokens` | integer | 아니오 | | CHECK 0 이상 |
| `cost_micro_usd` | integer | 아니오 | | 실제 비용(100만분의 1달러 단위). CHECK 0 이상. 정수라 더할 때 오차가 없다 |
| `error_code` | text | 아니오 | | 실패 이유 분류 |
| `created_at` | timestamptz | 예 | `now()` | |
| `finished_at` | timestamptz | 아니오 | | 처리 중이면 비어 있음. CHECK `finished_at >= created_at` |

- **사진 원본 열은 두지 않는다.** 인식이 끝나면 서버에서 버리고 폰에만 남기는 안을 기준으로 했다. 보관 여부는 아직 정하지 않았다 (4절 4번).
- 색인: ① `(owner_id, created_at DESC)` 내 인식 기록과 사용자별 집계 ② `(owner_id, card_id)` 명함을 지울 때 연결을 빨리 찾기.

### meetings: 회의 기록 (계획)

**주인 모듈**: 회의 기록 (`meetings`)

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
| `version` | integer | 예 | `1` | 판 번호. CHECK `version >= 1` |
| `created_at`, `updated_at` | timestamptz | 예 | | |

- 색인: `(owner_id, starts_at DESC)`. 내 회의 목록용.
- 녹음 파일은 글로 바꾼 뒤 지우는 안을 기준으로, 녹음 열은 두지 않았다.
- 기기 캘린더에 쓰는 사본에는 기본으로 제목과 참석자만 넣고, 요약은 사용자가 고를 때만 넣는다. 어느 캘린더에 썼는지와 일정 번호는 서버가 아니라 폰에 둔다 (4절 3번). 앱 저장과 캘린더 쓰기의 성공 여부는 따로 표시한다.

### meeting_attendees: 회의 참석자 (계획)

**주인 모듈**: 회의 기록 (`meetings`)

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

### exchanges: 명함 교환 (계획)

**주인 모듈**: 교환 (`exchange`)

QR·링크·NFC가 같은 표를 쓴다 ([005](decisions/005-contact-exchange.md)). 양쪽이 승인해야 끝난다.

**진행 순서**: ① 보내는 사람이 교환 주소를 만든다(대기) ② 로그인한 상대가 주소로 들어와 "확정"을 누르고 자기 명함과 내보낼 항목을 고른다(상대 확정) ③ 두 사람이 각자 상대와 상대가 보낼 내용을 보고 승인한다 ④ 마지막 승인과 명함 두 장 복사가 한 트랜잭션에서 일어난다(완료).

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `id` | uuid | 예 | | PK |
| `token_hash` | bytea | 예 | | 고유. 교환 주소 값의 SHA-256 해시만 둔다 |
| `channel` | text | 예 | | CHECK: `qr`, `link`, `nfc` |
| `sender_id` | uuid | 예 | | FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `sender_card_id` | text | 예 | | 보낸 사람의 내 명함. FK `cards.id`. 명함을 지우면 함께 지움 **[다른 모듈: 명함]** |
| `sender_fields` | text[] | 예 | | 보낸 사람이 내보낼 항목. 손글씨 메모는 넣을 수 없다 |
| `receiver_id` | uuid | 아니오 | | 확정한 상대. FK `users.id`. 함께 지움. 한 번 채우면 바꾸지 않는다 **[다른 모듈: 계정]** |
| `receiver_card_id` | text | 아니오 | | 상대의 내 명함. FK `cards.id`. 함께 지움 **[다른 모듈: 명함]** |
| `receiver_fields` | text[] | 아니오 | | 상대가 내보낼 항목. 메모 제외 |
| `sender_approved_at`, `receiver_approved_at` | timestamptz | 아니오 | | 각자 승인한 시각 |
| `status` | text | 예 | `'waiting'` | CHECK: `waiting`(대기), `matched`(상대 확정), `completed`(완료), `cancelled`(취소), `expired`(만료) |
| `expires_at` | timestamptz | 예 | | 유효 기한 |
| `created_at` | timestamptz | 예 | `now()` | |
| `completed_at` | timestamptz | 아니오 | | 완료되면 채움 |

| 색인과 제약 | 이유 |
|---|---|
| `token_hash` 고유 | 교환 주소로 교환을 찾는다 |
| `(sender_id, created_at DESC)` | 내가 보낸 교환 목록, 반복 교환 요청 제한 |
| `(receiver_id, created_at DESC)` | 내가 받은 교환 목록, 사용자 삭제 |
| `(sender_card_id)`, `(receiver_card_id)` | 명함을 지울 때 연결을 빨리 찾기 |
| `(expires_at) WHERE status = 'waiting'` | 만료된 대기 교환 정리 |
| CHECK `receiver_id <> sender_id` | 자기 자신과 교환 금지 |
| CHECK 승인 시각이 있으면 `receiver_id`도 있음 | 누구와 교환하는지 정해진 뒤에만 승인 |
| CHECK 완료면 상대, 상대 명함, 두 승인 시각, 완료 시각이 모두 있음 | 한쪽 승인만으로, 또는 상대 없이 끝나지 않게 |

- **승인 내용 고정**: 승인한 뒤 어느 쪽이든 명함이나 내보낼 항목을 바꾸면 서버가 두 승인 시각을 비우고 다시 승인받는다.
- **상태 바꾸기**: 확정, 승인, 취소, 만료는 "지금 상태와 참가자가 맞을 때만 바꾸기" 한 문장으로 처리해 동시에 온 요청이 둘 다 통과하지 않게 한다.
- **복사본 한 장**: 완료 때 각자의 `cards`에 새 줄이 생긴다(`source` = 교환). 명함 표의 고유 `(owner_id, origin_exchange_id)` 덕에 인터넷이 끊겨 다시 보내도 한 장만 생긴다. 명함 복사는 명함 모듈 창구를 같은 트랜잭션 안에서 부른다.
- **각 명함이 정말 그 사람의 내 명함인지**는 승인 트랜잭션 안에서 서버가 확인한다.
- **교환 주소 안전**: 주소 값은 32바이트 이상의 안전한 난수로 만든다. 서버·앱의 기록에는 주소 원문을 남기지 않고, 웹 명함 페이지는 다른 사이트로 주소를 넘기지 않게(리퍼러 끄기) 한다.
- **앱 없는 상대**: 웹 명함 페이지에서 보고 연락처로 저장만 한다. 이 표의 줄은 바뀌지 않는다. "보기"는 유효 기한 안에 여러 번 되고, "확정"만 로그인한 상대가 한 번 한다.
- **신고·차단**은 교환 모듈이 맡는다. 표는 아직 설계하지 않았다.

### usage_counters: 사용자별 사용량 (계획)

**주인 모듈**: 사용량 (`usage`)

| 열 | 타입 | 필수 | 기본값 | 제약과 설명 |
|---|---|---|---|---|
| `user_id` | uuid | 예 | | 기본 키(네 열 합침). FK `users.id`. 함께 지움 **[다른 모듈: 계정]** |
| `kind` | text | 예 | | 기본 키. CHECK: `scan`(촬영 인식), `summary`(회의 요약), `speech`(음성을 글로 바꾸기) |
| `period` | text | 예 | | 기본 키. CHECK: `day`, `month` |
| `period_start` | date | 예 | | 기본 키. 그날, 또는 그달 1일 (한국 시간 기준, 4절 5번) |
| `count` | integer | 예 | `0` | CHECK `count >= 0` |

- **한도 확인과 차감**: 하루 줄과 한 달 줄을 짧은 트랜잭션 하나에서 "한도보다 작을 때만 1 올리기"로 함께 올린다. 둘 중 하나라도 한도에 걸리면 모두 되돌린다. 한 달 사용량을 날짜 줄의 합으로 구하면, 자정 무렵 동시에 온 두 요청이 같은 합계를 읽고 둘 다 통과할 수 있어서 한 달 줄을 따로 둔다.
- 줄이 아직 없으면 0으로 만들면서 올린다. 한도가 0이면 처음부터 거절한다.

### daily_budget: 운영 전체 하루 예산 (계획)

**주인 모듈**: 사용량 (`usage`)

| 열 | 타입 | 필수 | 기본값 | 설명 |
|---|---|---|---|---|
| `day` | date | 예 | | PK |
| `reserved_micro_usd` | bigint | 예 | `0` | 지금 진행 중인 AI 호출의 예상 최대 비용 합. CHECK 0 이상 |
| `spent_micro_usd` | bigint | 예 | `0` | 끝난 호출의 실제 비용 합. CHECK 0 이상 |

- **호출 전 예약**: AI를 부르기 전에 "확정 금액 + 예약액 + 이번 예상 최대 비용"이 상한 이하일 때만 예약액을 올린다. 끝나면 예약을 빼고 실제 비용을 더한다. 사후 집계만 하면 동시에 온 호출이 함께 상한을 넘는다.
- 응답이 끊겨 비용이 났는지 모르면 예상 최대 비용을 쓴 것으로 정산한다. 촬영 인식, 회의 요약, 음성을 글로 바꾸기를 모두 포함한다.
- 상한 금액은 표가 아니라 서버 설정에 둔다. 구글 계정을 여러 개 만들어 사용자별 한도를 피해도 요금이 끝없이 늘지 않게 막는 마지막 장치다.
- 회의 요약과 음성 변환의 호출 기록(촬영 인식 기록과 같은 표)은 4단계(음성 녹음 요약)에서 설계한다.

## 3. 설계 원칙

- **시각**: 모두 `timestamptz`, 서버의 데이터베이스 연결 시간대는 UTC로 고정한다. 화면에 보일 때만 사용자 시간대로 바꾼다. 날짜 단위 한도는 따로 정한 시간대로 날짜를 자른다.
- **기본 키**: 지금 명함 번호는 서버가 만든 무작위 UUID를 32글자로 적은 문자열이다. 순서대로 늘어나는 번호와 달리 남의 번호를 짐작할 수 없다. 앱이 만드는 UUID는 명함 번호가 아니라 등록 요청 고유 번호다. 계획 표는 `uuid` 타입으로 적었다 (4절 2번).
- **사용자 격리**: 사용자 데이터를 담는 표에는 주인 열이 있다. 지금 명함은 번호로 줄을 찾은 뒤 응용 계층이 주인을 확인하고, 남의 명함이면 "없음"(404)으로 답해 있는지조차 알려 주지 않는다. 계획: ① 사용자 표는 자기 줄만 ② 교환은 두 참가자만 ③ 웹 명함 페이지는 유효한 교환 주소가 있을 때만 볼 수 있다. 여러 표를 잇는 곳은 주인을 넣은 복합 외래 키로 데이터베이스에서도 막는다.
- **동시 수정 감지**: 명함과 회의 기록에 판 번호를 둔다. 읽을 때의 판 번호가 그대로일 때만 고치고, 아니면 충돌(409)로 알린다.
- **삭제**: 사용자를 지우면 그 사용자의 모든 줄이 연쇄 삭제(`ON DELETE CASCADE`)되게 외래 키를 건다. 지우는 범위는 명함, 회의 기록, 인식 기록, 교환, 사용량이다. 처리한 요청은 외래 키가 없어 계정 모듈이 따로 지운다. 데이터베이스 밖에 있는 것(임시 파일, 외부 AI·음성 서비스 쪽 보관분)은 연쇄 삭제가 닿지 않으므로 서비스별로 따로 처리한다. 기기 캘린더에 쓴 사본과 상대가 이미 저장한 명함은 지울 수 없다.
- **개인정보 최소 보관**: 명함 사진 원본과 녹음 파일은 서버에 남기지 않는 안을 기준으로 했다. 교환 주소는 해시만 둔다. 서버 기록(로그)에는 접속 주소의 비밀번호, 교환 주소 원문, 개인정보를 남기지 않는다.
- **구조 변경**: 주인 모듈의 `migrations/` 폴더에 번호 붙은 SQL 파일(예: `meetings/migrations/0002_meetings.sql`)을 추가하고 적용한다. 실행기는 모든 모듈의 파일을 모아 번호 순서대로 적용하므로, 번호는 모든 모듈을 통틀어 겹치지 않게 한다. 적용 명령은 `server` 폴더에서 `uv run python -m namecard_server.shared.migrate`이고, `NAMECARD_DATABASE_URL`이 설정돼 있어야 한다. 이 주소가 없으면 서버는 메모리 저장소를 쓴다. 이미 적용한 파일은 고치지 않는다.

## 4. 정해야 할 것

| 번호 | 정할 것 | 선택지 | 추천 |
|---|---|---|---|
| 1 | 명함 주인을 글자에서 사용자 표 외래 키로 바꾸는 방법 | ① 기존 주인 값마다 사용자 줄을 만들고 외래 키를 건다<br>② 개발 데이터를 지우고 새 구조로 시작한다 | **정함: ②**. 시험 사용자 값은 구글 계정과 이어지지 않아 옮겨도 쓸모가 없다. `0004_cards_owner_users.sql`로 바꿨다. 이 파일은 데이터를 지우지 않고, 명함·메모·처리 기록 표가 모두 비어 있어야 적용된다(하나라도 있으면 멈춤) |
| 2 | 기본 키 타입 | ① 지금처럼 32글자 문자열<br>② PostgreSQL `uuid` 타입 | 새 사용자 표와 그 번호를 가리키는 열은 ②. 값 하나가 16바이트로 32글자 문자열보다 작고 형식이 자동으로 검사된다. 명함 번호까지 바꾸면 API 주소와 앱이 보는 번호 모양(하이픈)이 달라지므로, 명함 번호는 그 영향을 보고 따로 정한다 |
| 3 | 기기 캘린더 일정 번호를 둘 곳 | ① 폰 안 저장소<br>② 서버 표 | ①. 일정 번호는 그 폰에서만 뜻이 있다. 앱 계정, 회의 번호, 고른 캘린더, 일정 번호를 함께 둔다. 앱을 다시 깔거나 다른 폰에서 쓸 때 일정이 겹치지 않게 하는 규칙은 회의 기록 단계에서 정한다 |
| 4 | 명함 사진 원본 보관 | ① 인식 뒤 서버에서 버림<br>② 일정 기간 보관 | ①. 운영자 서버의 장기 보관 위험과 비용을 줄인다. 외부 AI 서비스 쪽 보관 기간은 별개로 확인한다. 인식 품질 분석이 필요하면 동의한 사진만 따로 모은다 |
| 5 | 한도의 "하루"를 나누는 시간대 | ① UTC<br>② 한국 시간 | ②, 사용자 한도와 운영 예산 모두. 한국 사용자 대상이라 하나로 맞추면 단순하다. 자정을 넘긴 호출은 예약한 날로 정산한다 |
| 6 | 처리한 요청 기록 보관 기간 | ① 무기한 (지금)<br>② 일정 기간 뒤 삭제 | ②. 다만 기간은 앱의 최대 재시도 기간을 먼저 정한 뒤 그보다 길게 잡는다. 기록이 지워진 뒤 같은 번호가 오면 명함이 한 장 더 생기기 때문이다. 정리 작업을 넣을 때 `created_at` 색인을 함께 검토한다 |
| 7 | 계정 삭제 시점 | ① 요청 즉시 완전 삭제<br>② 유예 기간 뒤 삭제 | ②. 실수로 누른 경우 되살릴 수 있다. 기간과 함께 정할 것: ① 유예 중 로그인과 교환을 막는 범위 ② 본인 확인 뒤 철회하는 곳(앱, 웹) ③ 로그인 정보와 교환 주소를 무효로 하는 시점 ④ 삭제 작업이 중간에 실패하면 이어서 처리하는 방법 |
| 8 | 처리한 요청 표를 다른 모듈도 쓰게 할 때 | ① 요청 종류 열을 두고 한 표를 같이 쓴다<br>② 모듈마다 표를 따로 둔다 | ①. 요청 종류 열은 메모 추가를 붙이면서 이미 넣었다. 지금은 기본 키가 (주인, 요청 고유 번호)라서 종류가 달라도 같은 번호면 409로 거절한다. 다른 모듈이 쓰기 시작할 때 기본 키에 종류를 넣을지 다시 본다 |
| 9 | 서버 로그인 정보의 저장 | ① 서버에 저장하지 않는 서명 토큰<br>② 서버 표에 저장하는 로그인 기록 | **정함: ②**. 로그아웃과 계정 삭제 때 바로 무효로 할 수 있다. `login_sessions` 표로 구현했다 |

## 5. 다른 문서와의 관계

- 전체 구조의 [데이터 모델](architecture.md#데이터-모델) 절은 이 문서로 안내만 한다. 모듈별로 고칠 코드와 문서는 [어디를 보나](README.md)에 있다.
- 명함 항목 검사 규칙의 원본은 서버 코드(`server/src/namecard_server/cards/domain.py`)다.
