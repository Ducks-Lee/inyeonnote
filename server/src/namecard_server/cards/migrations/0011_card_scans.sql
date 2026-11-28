-- 명함 촬영 인식 기록. 한 번의 시도마다 한 줄(실패해도 남긴다). 모델 비교와 비용 측정에 쓴다.
-- 사진 원본은 저장하지 않는다. 같은 사진을 알아보는 해시와, 재사용 기간(1시간) 동안 돌려줄 결과만 둔다.

CREATE TABLE card_scans (
    id                 uuid        PRIMARY KEY,
    owner_id           uuid        NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    -- 사용자가 결과를 확인해 저장한 명함(아직 채우지 않는다). 명함을 지우면 이 칸만 비운다
    card_id            text,
    -- 보낸 사진 바이트의 SHA-256(16진수). 같은 사진을 다시 보냈는지 알아보는 데만 쓴다
    image_sha256       text        NOT NULL CHECK (image_sha256 ~ '^[0-9a-f]{64}$'),
    model              text        NOT NULL,
    status             text        NOT NULL DEFAULT 'pending'
                                   CHECK (status IN ('pending', 'done', 'failed', 'refused', 'truncated')),
    input_tokens       integer     CHECK (input_tokens >= 0),
    output_tokens      integer     CHECK (output_tokens >= 0),
    cache_write_tokens integer     CHECK (cache_write_tokens >= 0),
    cache_read_tokens  integer     CHECK (cache_read_tokens >= 0),
    -- 실제 비용(마이크로달러). 요금이 났는지 모르면 예상 최대 비용
    cost_micro_usd     integer     CHECK (cost_micro_usd >= 0),
    error_code         text,
    -- 인식 결과(칸 값, 펜 글씨, 기타 글자). 재사용 기간이 지나면 정리 작업이 비운다
    reading            jsonb,
    created_at         timestamptz NOT NULL,
    finished_at        timestamptz CHECK (finished_at >= created_at),
    FOREIGN KEY (owner_id, card_id) REFERENCES cards (owner_id, id) ON DELETE SET NULL (card_id)
);

-- 내 인식 기록과 사용자별 집계, 같은 사진의 이전 결과 찾기
CREATE INDEX card_scans_owner_created_idx ON card_scans (owner_id, created_at DESC);
CREATE INDEX card_scans_owner_image_idx ON card_scans (owner_id, image_sha256, created_at DESC);
-- 같은 사진의 인식이 동시에 두 번 돌지 않게(처리 중인 것만)
CREATE UNIQUE INDEX card_scans_one_pending_idx ON card_scans (owner_id, image_sha256) WHERE status = 'pending';
-- 명함을 지울 때 이 명함을 가리키는 기록을 빨리 찾기(외래 키의 연결 비우기)
CREATE INDEX card_scans_owner_card_idx ON card_scans (owner_id, card_id) WHERE card_id IS NOT NULL;
-- 결과 비우기 정리 작업
CREATE INDEX card_scans_reading_created_idx ON card_scans (created_at) WHERE reading IS NOT NULL;
