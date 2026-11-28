-- 같은 사람 명함 합치기: 합친 기록 표, "예전 정보" 메모 출처(merged), 처리한 요청 종류(merge_cards, undo_merge).
-- 합치기는 먼저 저장한 명함을 남기고, 다른 명함의 메모를 옮긴 뒤 지운다. 지운 명함의 사본은 되돌리기 기한까지만 둔다.
-- 회의 참석자·촬영 인식 기록을 옮긴 내역 칸은 그 표가 생길 때 추가한다.

ALTER TABLE card_notes DROP CONSTRAINT card_notes_source_check;
ALTER TABLE card_notes ADD CONSTRAINT card_notes_source_check
    CHECK (source IN ('handwriting', 'typed', 'merged'));

ALTER TABLE processed_requests DROP CONSTRAINT processed_requests_kind_check;
ALTER TABLE processed_requests ADD CONSTRAINT processed_requests_kind_check
    CHECK (kind IN ('register_card', 'add_note', 'merge_cards', 'undo_merge'));

CREATE TABLE card_merges (
    id                   uuid        PRIMARY KEY,
    owner_id             uuid        NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    -- 남긴 명함. 그 명함을 지우면 이 기록도 지운다(이어서 합치면 앞 합치기는 되돌릴 수 없게 된다)
    target_card_id       text        NOT NULL,
    -- 지운 명함의 번호. 명함이 이미 없으므로 외래 키는 없다. 되돌릴 때 같은 번호로 되살린다
    source_card_id       text        NOT NULL,
    -- 지운 명함의 칸, 판 번호, 시각. 되돌리면 비운다
    source_snapshot      jsonb,
    -- 합치기 전 남긴 명함의 칸 값. 되돌리면 비운다
    target_before        jsonb,
    -- 합친 직후 남긴 명함의 판 번호. 되돌릴 때 그사이 고쳤는지 본다
    target_version_after integer     NOT NULL CHECK (target_version_after >= 1),
    moved_note_ids       text[]      NOT NULL DEFAULT '{}',
    past_info_note_id    text,
    created_at           timestamptz NOT NULL,
    undo_until           timestamptz NOT NULL,
    undone_at            timestamptz,
    FOREIGN KEY (owner_id, target_card_id) REFERENCES cards (owner_id, id) ON DELETE CASCADE,
    -- 되돌린 기록에는 사본이 남지 않는다
    CHECK (undone_at IS NULL OR (source_snapshot IS NULL AND target_before IS NULL))
);

-- 내 합친 기록 목록
CREATE INDEX card_merges_owner_created_idx ON card_merges (owner_id, created_at DESC);
-- 기한이 지난 기록을 지우는 정리 작업
CREATE INDEX card_merges_undo_until_idx ON card_merges (undo_until);
-- 남긴 명함 화면에서 되돌리기 버튼을 보일지 확인
CREATE INDEX card_merges_owner_target_idx ON card_merges (owner_id, target_card_id);

-- 처리한 요청 기록: 명함이나 메모를 지우면 그 내용이 담긴 기록의 사본을 비운다(번호만 남겨 다시 오면 "이미 지움"으로 답한다).
-- card_ids: 응답 사본에 내용이 담긴 명함 번호, note_id: 메모 추가 기록의 메모 번호
ALTER TABLE processed_requests ADD COLUMN card_ids text[] NOT NULL DEFAULT '{}';
ALTER TABLE processed_requests ADD COLUMN note_id text;
ALTER TABLE processed_requests ADD COLUMN forgotten_at timestamptz;
ALTER TABLE processed_requests ALTER COLUMN request DROP NOT NULL;
ALTER TABLE processed_requests ALTER COLUMN response DROP NOT NULL;
ALTER TABLE processed_requests ADD CONSTRAINT processed_requests_forgotten_check
    CHECK ((forgotten_at IS NULL) = (request IS NOT NULL AND response IS NOT NULL));
UPDATE processed_requests SET card_ids = ARRAY[response ->> 'id'] WHERE kind = 'register_card';
UPDATE processed_requests SET card_ids = ARRAY[response ->> 'card_id'], note_id = response ->> 'id' WHERE kind = 'add_note';
-- 24시간이 지난 기록을 지우는 정리 작업
CREATE INDEX processed_requests_created_idx ON processed_requests (created_at);
