-- 회의 녹음 처리 기록(결정 기록 009). 회의 하나에 하나. 녹음 파일은 서버 디스크에 잠깐 두고 글로 바꾸면 지운다.
-- 여기에는 처리 상태, 녹음 길이, 전체 글, 요약, 실패 이유만 남는다.

CREATE TABLE meeting_recordings (
    id                uuid        PRIMARY KEY,
    owner_id          uuid        NOT NULL,
    meeting_id        uuid        NOT NULL,
    status            text        NOT NULL CHECK (status IN ('transcribing', 'summarizing', 'done', 'failed')),
    duration_seconds  integer     NOT NULL CHECK (duration_seconds BETWEEN 0 AND 10800),
    transcript        text        NOT NULL DEFAULT '' CHECK (char_length(transcript) <= 400000),
    summary           text        NOT NULL DEFAULT '' CHECK (char_length(summary) <= 5000),
    error             text        NOT NULL DEFAULT '' CHECK (char_length(error) <= 500),
    created_at        timestamptz NOT NULL,
    updated_at        timestamptz NOT NULL,
    -- 앱이 녹음 한 건마다 만든 번호. 같은 녹음을 다시 보내면 처음 결과를 돌려준다(요금 두 번 방지)
    upload_key        uuid,
    -- 올릴 때 잡은 녹음 분량(분)과 날짜(한국 시간). 서버가 다시 켜져 처리가 끊기면 이 값으로 돌려준다
    billed_minutes    integer     NOT NULL DEFAULT 0 CHECK (billed_minutes BETWEEN 0 AND 180),
    billed_on         date,
    -- 회의 하나에 녹음 기록 하나. 다시 올리면 이 줄을 바꾼다
    UNIQUE (owner_id, meeting_id),
    -- 회의를 지우거나 계정을 지우면(회의가 함께 지워져) 녹음 기록도 지운다. 주인을 함께 넣어 남의 회의에 붙지 않게 한다
    FOREIGN KEY (owner_id, meeting_id) REFERENCES meetings (owner_id, id) ON DELETE CASCADE
);

-- 서버를 켤 때 처리하다 끊긴 기록 찾기
CREATE INDEX meeting_recordings_in_progress_idx ON meeting_recordings (status)
    WHERE status IN ('transcribing', 'summarizing');
