-- 명함 메모를 여러 개로: 메모 표를 새로 만들고, 기존 메모 칸(cards.memo)의 내용을 직접 입력 메모 하나로 옮긴다.

-- 메모가 (주인, 명함)으로 명함을 가리키게 해 남의 명함에 메모가 붙지 않게 한다
ALTER TABLE cards ADD CONSTRAINT cards_owner_id_id_key UNIQUE (owner_id, id);

CREATE TABLE card_notes (
    id          text        PRIMARY KEY,
    card_id     text        NOT NULL,
    owner_id    text        NOT NULL,
    text        text        NOT NULL CHECK (char_length(text) BETWEEN 1 AND 2000),
    -- handwriting: 명함에 펜으로 적은 글씨(촬영 인식), typed: 사용자가 직접 입력
    source      text        NOT NULL CHECK (source IN ('handwriting', 'typed')),
    created_at  timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL,
    version     integer     NOT NULL DEFAULT 1 CHECK (version >= 1),
    FOREIGN KEY (owner_id, card_id) REFERENCES cards (owner_id, id) ON DELETE CASCADE
);

-- 명함 하나의 메모를 만든 순서로 읽기
CREATE INDEX card_notes_card_created_idx ON card_notes (card_id, created_at, id);
-- 내 명함 목록을 읽을 때 내 메모를 한 번에 읽기
CREATE INDEX card_notes_owner_idx ON card_notes (owner_id);

INSERT INTO card_notes (id, card_id, owner_id, text, source, created_at, updated_at)
SELECT replace(gen_random_uuid()::text, '-', ''), id, owner_id, left(memo, 2000), 'typed', updated_at, updated_at
FROM cards
WHERE memo <> '';

ALTER TABLE cards DROP COLUMN memo;

-- 처리한 요청 기록: 명함 등록 말고 메모 추가도 담도록 종류 칸을 두고, 사본 칸 이름을 일반화한다
ALTER TABLE processed_requests RENAME COLUMN request_fields TO request;
ALTER TABLE processed_requests RENAME COLUMN response_card TO response;
ALTER TABLE processed_requests
    ADD COLUMN kind text NOT NULL DEFAULT 'register_card' CHECK (kind IN ('register_card', 'add_note'));
ALTER TABLE processed_requests ALTER COLUMN kind DROP DEFAULT;

-- 기존 등록 기록을 새 모양으로: 요청은 {fields, notes}, 돌려준 명함에서 memo를 빼고 notes를 둔다.
-- 메모를 넣어 등록한 기록은 그 메모를 notes에 그대로 옮긴다. 같은 번호로 다시 보냈을 때 처음과 같은 요청으로 보고,
-- 돌려주는 명함에도 메모가 있게 하기 위해서다. 돌려줄 메모의 번호는 위에서 옮긴 메모의 번호를 쓴다.
UPDATE processed_requests p
SET request  = jsonb_build_object(
        'fields', p.request - 'memo',
        'notes', CASE WHEN coalesce(p.request ->> 'memo', '') <> ''
                      THEN jsonb_build_array(jsonb_build_object('text', left(p.request ->> 'memo', 2000), 'source', 'typed'))
                      ELSE '[]'::jsonb END),
    response = jsonb_set(p.response, '{fields}', (p.response -> 'fields') - 'memo') || jsonb_build_object(
        'notes', CASE WHEN coalesce(p.response -> 'fields' ->> 'memo', '') <> ''
                      THEN jsonb_build_array(jsonb_build_object(
                          'id', coalesce(
                              (SELECT n.id FROM card_notes n WHERE n.card_id = p.response ->> 'id' ORDER BY n.created_at, n.id LIMIT 1),
                              replace(gen_random_uuid()::text, '-', '')),
                          'card_id', p.response ->> 'id',
                          'owner_id', p.response ->> 'owner_id',
                          'text', left(p.response -> 'fields' ->> 'memo', 2000),
                          'source', 'typed',
                          'created_at', p.response ->> 'created_at',
                          'updated_at', p.response ->> 'created_at',
                          'version', 1))
                      ELSE '[]'::jsonb END)
WHERE p.kind = 'register_card';
