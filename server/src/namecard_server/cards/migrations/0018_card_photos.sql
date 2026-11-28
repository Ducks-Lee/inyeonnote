-- 0018: 명함 사진 한 장(얼굴이나 로고).
-- 교환으로 받은 명함에는 상대가 공개해 둔 사진의 복사본이 들어가고(source_user_id에 보낸 사람), 사용자가 직접 붙인 사진은
-- source_user_id가 비어 있다. 보낸 사람이 사진을 지우거나 바꾸거나 비공개로 돌리거나 계정을 지우면 그 사람에게서 받은
-- 복사본을 모두 지운다.
-- 명함 번호에 외래 키를 걸지 않는다. 합치기로 지운 명함의 사진을 되돌리기 기한까지 남겨 두었다가, 되돌리면 같은 번호로
-- 되살아난 명함에 다시 보이게 하려는 것이다. 명함이 없고 되살릴 합친 기록도 없는 사진은 정리 작업이 지운다.

CREATE TABLE card_photos (
    card_id        text        PRIMARY KEY,
    owner_id       uuid        NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    photo_id       text        NOT NULL,  -- 사진을 붙일 때마다 바뀌는 번호. 앱이 캐시 열쇠로 쓴다
    jpeg           bytea       NOT NULL CHECK (octet_length(jpeg) BETWEEN 1 AND 524288),
    -- 교환으로 받은 복사본이면 보낸 사람. 그 사람의 사용자 줄이 지워질 때도 함께 지운다
    source_user_id uuid        REFERENCES users (id) ON DELETE CASCADE,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX card_photos_owner_idx ON card_photos (owner_id);
CREATE INDEX card_photos_source_idx ON card_photos (source_user_id) WHERE source_user_id IS NOT NULL;
