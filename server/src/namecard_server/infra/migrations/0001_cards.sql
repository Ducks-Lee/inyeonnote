-- 명함과 처리한 등록 요청

CREATE TABLE cards (
    id          text        PRIMARY KEY,
    owner_id    text        NOT NULL,
    name        text        NOT NULL DEFAULT '',
    company     text        NOT NULL DEFAULT '',
    department  text        NOT NULL DEFAULT '',
    title       text        NOT NULL DEFAULT '',
    -- 전화번호 목록. 순서를 지키고 명함과 늘 함께 읽고 쓰므로 배열 한 칸에 둔다.
    -- 번호로 사람을 찾는 기능이 생기면 GIN 색인을 붙이거나 별도 표로 나눈다.
    phones      text[]      NOT NULL DEFAULT '{}',
    email       text        NOT NULL DEFAULT '',
    address     text        NOT NULL DEFAULT '',
    website     text        NOT NULL DEFAULT '',
    memo        text        NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL,
    version     integer     NOT NULL DEFAULT 1 CHECK (version >= 1)
);

-- 내 명함 목록(최근 등록 순)
CREATE INDEX cards_owner_created_idx ON cards (owner_id, created_at DESC);

-- 같은 요청 고유 번호(Idempotency-Key)로 다시 온 등록 요청에 처음 결과를 돌려주기 위한 기록.
-- 명함이 나중에 고쳐지거나 지워져도 처음 돌려준 내용을 그대로 돌려주므로 명함을 참조하지 않고 사본을 둔다.
CREATE TABLE processed_requests (
    owner_id        text        NOT NULL,
    idempotency_key text        NOT NULL,
    request_fields  jsonb       NOT NULL,
    response_card   jsonb       NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, idempotency_key)
);
