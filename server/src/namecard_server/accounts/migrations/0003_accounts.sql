-- 계정 모듈의 표: 사용자, 로그인 수단, 서버 로그인 기록. 주인 모듈: accounts
-- 사용자 번호는 uuid. 시각은 UTC timestamptz.

CREATE TABLE users (
    id uuid PRIMARY KEY,
    display_name text NOT NULL DEFAULT '' CHECK (char_length(display_name) <= 100),
    created_at timestamptz NOT NULL DEFAULT now(),
    -- 계정 삭제를 요청한 시각. 비어 있으면 정상 계정. 삭제 절차는 아직 없다
    deletion_requested_at timestamptz
);

-- 사용자 한 명에 로그인 수단 여러 개(지금은 구글, 나중에 카카오 등)를 연결한다
CREATE TABLE login_identities (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider IN ('google')),
    -- 그 서비스가 준 사용자 고유 번호(구글의 sub). 로그인 판단은 이 값으로만 한다
    subject text NOT NULL CHECK (char_length(subject) BETWEEN 1 AND 255),
    -- 보여 주기용. 서비스가 확인한 이메일만 넣는다. 바뀔 수 있어 로그인 판단에 쓰지 않는다
    email text CHECK (email IS NULL OR char_length(email) <= 320),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, subject)
);
CREATE INDEX login_identities_user_id_idx ON login_identities (user_id);

-- 서버 로그인 기록. 토큰 원문은 저장하지 않고 SHA-256 해시(32바이트)만 둔다.
-- 로그아웃하면 revoked_at을 채운다. 만료나 폐기된 줄을 지우는 정리 작업은 아직 없다
CREATE TABLE login_sessions (
    token_hash bytea PRIMARY KEY CHECK (octet_length(token_hash) = 32),
    user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CHECK (expires_at > created_at)
);
CREATE INDEX login_sessions_user_id_idx ON login_sessions (user_id);
