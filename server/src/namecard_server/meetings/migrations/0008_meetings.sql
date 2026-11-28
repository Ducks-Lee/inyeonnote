-- 회의 기록과 참석자. 원본은 서버에 두고, 기기 캘린더에는 앱이 사본을 쓴다(결정 기록 004).

CREATE TABLE meetings (
    id          uuid        PRIMARY KEY,
    owner_id    uuid        NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    title       text        NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    starts_at   timestamptz NOT NULL,
    ends_at     timestamptz NOT NULL,
    -- timestamptz는 시간대 이름을 남기지 않는다. 캘린더에 쓸 때 필요해서 따로 둔다(예: Asia/Seoul). 이름 검사는 서버가 한다
    time_zone   text        NOT NULL CHECK (char_length(time_zone) BETWEEN 1 AND 64),
    body        text        NOT NULL DEFAULT '' CHECK (char_length(body) <= 20000),
    summary     text        NOT NULL DEFAULT '' CHECK (char_length(summary) <= 5000),
    version     integer     NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at  timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL,
    CHECK (ends_at >= starts_at),
    -- 참석자 표가 (주인, 회의)로 가리키게 해 남의 회의에 줄이 붙지 않게 한다
    UNIQUE (owner_id, id)
);

-- 내 회의 목록(최근 회의부터)
CREATE INDEX meetings_owner_starts_idx ON meetings (owner_id, starts_at DESC);

CREATE TABLE meeting_attendees (
    meeting_id  uuid NOT NULL,
    card_id     text NOT NULL,
    owner_id    uuid NOT NULL,
    PRIMARY KEY (meeting_id, card_id),
    FOREIGN KEY (owner_id, meeting_id) REFERENCES meetings (owner_id, id) ON DELETE CASCADE,
    -- 명함을 지우면 그 참석자 줄만 지운다(회의는 남는다). 명함 서비스도 지우기 전에 회의 기록 창구로 줄을 지운다.
    -- 주인을 함께 넣어 A의 회의에 B의 명함이 붙는 일을 데이터베이스가 막는다
    FOREIGN KEY (owner_id, card_id) REFERENCES cards (owner_id, id) ON DELETE CASCADE
);

-- 명함 화면의 "이 사람과 한 회의" 목록
CREATE INDEX meeting_attendees_owner_card_idx ON meeting_attendees (owner_id, card_id);

-- 처리한 요청 기록(공통 표): 회의 저장 요청을 담고, 회의를 지울 때 사본을 비울 수 있게 회의 번호 칸을 둔다
ALTER TABLE processed_requests DROP CONSTRAINT processed_requests_kind_check;
ALTER TABLE processed_requests ADD CONSTRAINT processed_requests_kind_check
    CHECK (kind IN ('register_card', 'add_note', 'merge_cards', 'undo_merge', 'create_meeting'));
-- meeting_ids: 응답 사본에 내용이 담긴 회의 번호
ALTER TABLE processed_requests ADD COLUMN meeting_ids text[] NOT NULL DEFAULT '{}';
