-- 계정 삭제 유예 기간과 삭제 계정 보관 표. 주인 모듈: accounts
-- 삭제를 요청하면 users.deletion_requested_at에 시각을 적고, 30일 뒤 1시간 주기 정리 작업이 완전히 지운다.
-- 완전히 지울 때 아래 표에 최소 기록만 남기고, 1년이 지나면 이 기록도 지운다.

-- 유예 기간이 끝난 사용자를 찾는 정리 작업용
CREATE INDEX users_deletion_requested_at_idx ON users (deletion_requested_at)
    WHERE deletion_requested_at IS NOT NULL;

CREATE TABLE deleted_accounts (
    id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- 지운 사용자의 번호. 사용자 줄은 이미 없으므로 외래 키를 걸지 않는다
    user_id               uuid        NOT NULL,
    -- 구글 사용자 번호(sub)의 HMAC-SHA256 지문(32바이트). 원문은 두지 않는다. 로그인 수단이 없던 사용자는 비어 있다
    identity_fingerprint  bytea       CHECK (identity_fingerprint IS NULL OR octet_length(identity_fingerprint) = 32),
    created_at            timestamptz NOT NULL,
    deletion_requested_at timestamptz NOT NULL,
    deleted_at            timestamptz NOT NULL,
    -- 지운 달의 1일(한국 시간)과 그 달 촬영 인식 사용 횟수. 같은 달에 다시 가입하면 이어받는다
    scan_month            date,
    scan_month_count      integer     NOT NULL DEFAULT 0 CHECK (scan_month_count >= 0)
);

CREATE INDEX deleted_accounts_fingerprint_idx ON deleted_accounts (identity_fingerprint, deleted_at DESC)
    WHERE identity_fingerprint IS NOT NULL;
CREATE INDEX deleted_accounts_deleted_at_idx ON deleted_accounts (deleted_at);
