-- 합친 기록에 다른 모듈의 연결(지금은 회의 참석자)을 옮긴 기록을 남긴다. 되돌릴 때 그 연결을 되살린 명함으로 돌려보낸다.
-- 모양은 연결을 가진 모듈이 정한다(회의 기록: [{"meeting_id": ..., "already_attended": true|false}, ...]).
ALTER TABLE card_merges ADD COLUMN moved_links jsonb NOT NULL DEFAULT '[]'::jsonb;
