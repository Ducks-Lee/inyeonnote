-- 처리한 요청 기록: 메모 번호를 하나(note_id)에서 목록(note_ids)으로 바꾼다.
-- 명함 등록 기록의 응답 사본에도 처음 붙인 메모들이 들어 있다. 그 메모를 지우면 등록 기록의 사본도 비워야
-- 같은 번호로 다시 보냈을 때 지운 메모 내용이 돌아오지 않는다.
-- note_ids: 응답 사본에 내용이 담긴 메모 번호(명함 등록이면 처음 메모들, 메모 추가면 그 메모, 합치기·되돌리기면 결과 명함의 메모들)

ALTER TABLE processed_requests ADD COLUMN note_ids text[] NOT NULL DEFAULT '{}';
UPDATE processed_requests SET note_ids = ARRAY[note_id] WHERE note_id IS NOT NULL;
UPDATE processed_requests p
SET note_ids = ARRAY(SELECT n ->> 'id' FROM jsonb_array_elements(p.response -> 'notes') AS n)
WHERE p.kind = 'register_card' AND p.response IS NOT NULL;
ALTER TABLE processed_requests DROP COLUMN note_id;
