-- 사용량 한도: 사용자별 하루·한 달 횟수와 운영 전체 하루 예산.
-- 하루와 한 달은 한국 시간으로 나눈다. 돈은 정수 마이크로달러(100만분의 1달러)다.

CREATE TABLE usage_counters (
    user_id      uuid    NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    kind         text    NOT NULL CHECK (kind IN ('scan', 'summary', 'speech')),
    period       text    NOT NULL CHECK (period IN ('day', 'month')),
    -- 그날, 또는 그달 1일(한국 시간)
    period_start date    NOT NULL,
    count        integer NOT NULL DEFAULT 0 CHECK (count >= 0),
    PRIMARY KEY (user_id, kind, period, period_start)
);

CREATE TABLE daily_budget (
    day                date   PRIMARY KEY,
    -- 지금 진행 중인 AI 호출의 예상 최대 비용 합
    reserved_micro_usd bigint NOT NULL DEFAULT 0 CHECK (reserved_micro_usd >= 0),
    -- 끝난 호출의 실제 비용 합
    spent_micro_usd    bigint NOT NULL DEFAULT 0 CHECK (spent_micro_usd >= 0)
);
