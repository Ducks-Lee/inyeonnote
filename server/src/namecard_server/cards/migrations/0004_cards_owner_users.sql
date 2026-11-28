-- 명함 주인을 시험 사용자 글자에서 계정 모듈의 사용자 번호(users.id, uuid)로 바꾼다.
-- 시험 사용자 글자는 구글 계정과 이어지지 않아 옮길 수 없다. 개발 데이터를 지우고 새로 시작하는 안을 따른다.
-- 다만 이 파일이 데이터를 지우지는 않는다. 명함·메모·처리 기록이 하나라도 있으면 멈춘다(사람이 확인한 뒤 비우고 다시 실행).

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM cards) OR EXISTS (SELECT 1 FROM card_notes) OR EXISTS (SELECT 1 FROM processed_requests) THEN
        RAISE EXCEPTION '명함·메모·처리 기록이 남아 있어 주인 열을 바꾸지 않습니다. 개발 데이터를 비운 뒤 다시 실행하세요';
    END IF;
END $$;

-- 메모 → 명함 복합 외래 키는 열 타입을 바꾸는 동안 잠시 풀었다가 다시 건다
ALTER TABLE card_notes DROP CONSTRAINT card_notes_owner_id_card_id_fkey;
ALTER TABLE cards DROP CONSTRAINT cards_owner_id_id_key;

ALTER TABLE cards ALTER COLUMN owner_id TYPE uuid USING owner_id::uuid;
ALTER TABLE card_notes ALTER COLUMN owner_id TYPE uuid USING owner_id::uuid;

ALTER TABLE cards ADD CONSTRAINT cards_owner_id_id_key UNIQUE (owner_id, id);
ALTER TABLE card_notes ADD CONSTRAINT card_notes_owner_id_card_id_fkey
    FOREIGN KEY (owner_id, card_id) REFERENCES cards (owner_id, id) ON DELETE CASCADE;

-- 사용자를 지우면 그 사람의 명함도 지운다(메모는 명함을 따라 지워진다). 계정 모듈의 표를 가리키는 모듈 사이 외래 키다
ALTER TABLE cards ADD CONSTRAINT cards_owner_id_fkey
    FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE;

-- 처리한 요청 기록은 공통 모듈 소유라 계정 모듈에 기대지 않는다. 타입만 uuid로 맞추고 외래 키는 걸지 않는다.
-- 계정을 지울 때는 계정 모듈이 공통 모듈 창구로 그 사용자의 기록을 지운다(계정 삭제 기능과 함께 만든다. 아직 없다).
ALTER TABLE processed_requests ALTER COLUMN owner_id TYPE uuid USING owner_id::uuid;
