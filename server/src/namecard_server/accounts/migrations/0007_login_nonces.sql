-- 구글 로그인 일회용 번호(nonce). 주인 모듈: accounts
-- 서버가 번호를 내주면 한 줄을 넣고, 그 번호가 실린 구글 확인증으로 로그인하면 used_at을 채운다.
-- 원문은 저장하지 않고 SHA-256 해시(32바이트)만 둔다. 기한이 지난 줄은 새 번호를 내줄 때마다 지운다.

CREATE TABLE login_nonces (
    nonce_hash bytea PRIMARY KEY CHECK (octet_length(nonce_hash) = 32),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    CHECK (expires_at > created_at)
);
-- 기한이 지난 번호를 지우는 정리 작업
CREATE INDEX login_nonces_expires_at_idx ON login_nonces (expires_at);
