-- 0017: 내 전자명함 사진 한 장(얼굴 사진이나 로고).
-- 사진 파일 저장소(클라우드 스토리지)가 아직 없어, 서버가 정사각형 512px JPEG로 다시 만든 작은 그림을 DB에 둔다.
-- 공개 칸 목록에 "photo"를 더한다. 사진은 사용자가 직접 올려야 생기므로 이름·회사·직함처럼 기본 공개다.

ALTER TABLE my_cards ADD COLUMN photo_id text;  -- 사진을 올릴 때마다 바뀌는 번호. 사진이 없으면 NULL

ALTER TABLE my_cards DROP CONSTRAINT my_cards_public_fields_check;
ALTER TABLE my_cards ADD CONSTRAINT my_cards_public_fields_check
    CHECK (public_fields <@ ARRAY['name', 'company', 'department', 'title', 'phones', 'email', 'address',
                                  'website', 'career', 'interests', 'photo']::text[]);
ALTER TABLE my_cards ALTER COLUMN public_fields SET DEFAULT '{name,company,title,photo}';
-- 이미 만든 전자명함에도 같은 기본값을 준다(아직 사진이 하나도 없어 지금 보이는 내용은 바뀌지 않는다)
UPDATE my_cards SET public_fields = array_append(public_fields, 'photo') WHERE NOT ('photo' = ANY (public_fields));

CREATE TABLE my_card_photos (
    user_id    uuid        PRIMARY KEY REFERENCES my_cards (user_id) ON DELETE CASCADE,
    -- my_cards.photo_id와 같은 번호. 공개 여부를 본 명함 줄과 같은 사진일 때만 내보낸다
    photo_id   text        NOT NULL,
    jpeg       bytea       NOT NULL CHECK (octet_length(jpeg) BETWEEN 1 AND 524288),
    updated_at timestamptz NOT NULL DEFAULT now()
);
