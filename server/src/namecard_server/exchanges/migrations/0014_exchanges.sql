-- 0014: 명함 교환. 내 전자명함(my_cards)과 교환 요청(exchange_requests).
-- 웹 명함 주소 값(link_token)은 추측할 수 없는 난수다. 사용자가 [링크 새로 만들기]를 누르면 바뀌고 이전 주소는 열리지 않는다.
-- 교환 요청은 B가 A의 웹 명함을 보고 보내며(B의 승인), A가 승인하면 끝난다. 끝나면 양쪽 명함 목록에 서로의 명함이 생긴다.

CREATE TABLE my_cards (
    user_id       uuid        PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    name          text        NOT NULL DEFAULT '',
    company       text        NOT NULL DEFAULT '',
    department    text        NOT NULL DEFAULT '',
    title         text        NOT NULL DEFAULT '',
    phones        text[]      NOT NULL DEFAULT '{}',
    email         text        NOT NULL DEFAULT '',
    address       text        NOT NULL DEFAULT '',
    website       text        NOT NULL DEFAULT '',
    career        text        NOT NULL DEFAULT '' CHECK (char_length(career) <= 1000),
    interests     text        NOT NULL DEFAULT '' CHECK (char_length(interests) <= 500),
    -- 공개할 칸 이름. 웹 명함, 미리보기, 교환으로 보내는 내용은 이 칸만 쓴다
    public_fields text[]      NOT NULL DEFAULT '{name,company,title}'
        CHECK (public_fields <@ ARRAY['name', 'company', 'department', 'title', 'phones', 'email', 'address',
                                      'website', 'career', 'interests']::text[]),
    link_token    text        NOT NULL UNIQUE CHECK (char_length(link_token) >= 32),
    version       integer     NOT NULL DEFAULT 1,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE exchange_requests (
    id                uuid        PRIMARY KEY,
    owner_id          uuid        NOT NULL REFERENCES users (id) ON DELETE CASCADE,  -- 웹 명함 주인(승인하는 사람)
    requester_id      uuid        NOT NULL REFERENCES users (id) ON DELETE CASCADE,  -- 요청한 사람
    requester_card    jsonb       NOT NULL,  -- 요청할 때의 요청한 사람 공개 명함
    channel           text        NOT NULL CHECK (channel IN ('qr', 'link', 'nfc')),
    status            text        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at        timestamptz NOT NULL,
    expires_at        timestamptz NOT NULL,
    decided_at        timestamptz,
    owner_card_id     text,  -- 승인 뒤 주인의 명함 목록에 생긴 요청한 사람 명함(명함 모듈을 가리키지 않는 번호 값)
    requester_card_id text,  -- 승인 뒤 요청한 사람의 명함 목록에 생긴 주인 명함
    CHECK (owner_id <> requester_id),
    CHECK ((status = 'pending') = (decided_at IS NULL)),
    CHECK ((status = 'approved') = (owner_card_id IS NOT NULL AND requester_card_id IS NOT NULL))
);

-- 같은 두 사람 사이에 승인 기다리는 요청은 하나만
CREATE UNIQUE INDEX exchange_requests_one_pending ON exchange_requests (owner_id, requester_id) WHERE status = 'pending';
CREATE INDEX exchange_requests_owner_idx ON exchange_requests (owner_id, created_at DESC);
CREATE INDEX exchange_requests_requester_idx ON exchange_requests (requester_id, created_at DESC);
CREATE INDEX exchange_requests_expires_idx ON exchange_requests (expires_at);
