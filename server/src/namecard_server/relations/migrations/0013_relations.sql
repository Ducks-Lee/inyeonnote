-- 인맥 관리: 관계 분류, 명함과 분류의 연결, 연락 기록, 사람별 알림 설정, 사용자 기본 설정(인맥 관리 설계안).
-- 알림 계산은 폰이 한다. 서버는 기록과 설정, 계산에 쓸 자료(마지막 연락일 등)만 둔다.

-- 사용자 기본 설정. 처음 인맥 관리 화면을 열 때 만든다(기본 분류 목록도 그때 한 번 만든다)
CREATE TABLE relation_preferences (
    user_id               uuid    PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    enabled               boolean NOT NULL DEFAULT false,  -- 알림 켬. 처음에는 꺼 두고 사용자가 켠다
    default_interval_days integer NOT NULL DEFAULT 90 CHECK (default_interval_days BETWEEN 1 AND 3650),
    enabled_on            date,                            -- 알림을 켠 날. 켜자마자 알림이 쏟아지지 않게 기준일로 쓴다
    defaults_created      boolean NOT NULL DEFAULT false   -- 기본 분류 목록을 만들었는지(지운 기본 분류를 되살리지 않기 위해)
);

-- 관계 분류. parent_id가 비면 큰 분류, 있으면 세부 분류. 두 단계까지만(서버가 저장 전에 확인)
CREATE TABLE relation_groups (
    id            uuid    PRIMARY KEY,
    owner_id      uuid    NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    parent_id     uuid,
    name          text    NOT NULL CHECK (char_length(name) BETWEEN 1 AND 40),
    sort_order    integer NOT NULL DEFAULT 0,
    interval_days integer CHECK (interval_days BETWEEN 1 AND 3650),  -- 비면 위 단계(큰 분류, 기본값)를 따른다
    notify        text    NOT NULL DEFAULT 'follow' CHECK (notify IN ('follow', 'on', 'off')),
    created_at    timestamptz NOT NULL,
    UNIQUE (owner_id, id),
    -- 큰 분류를 지우면 세부 분류도 함께 지운다. 주인을 함께 넣어 남의 분류 아래에 붙지 않게 한다
    FOREIGN KEY (owner_id, parent_id) REFERENCES relation_groups (owner_id, id) ON DELETE CASCADE
);
-- 이름 중복 금지: 큰 분류끼리, 같은 큰 분류 안의 세부 분류끼리
CREATE UNIQUE INDEX relation_groups_top_name_idx ON relation_groups (owner_id, name) WHERE parent_id IS NULL;
CREATE UNIQUE INDEX relation_groups_sub_name_idx ON relation_groups (owner_id, parent_id, name) WHERE parent_id IS NOT NULL;

-- 명함과 분류의 연결. 한 명함에 여러 분류. 명함이나 분류를 지우면 연결만 지운다
CREATE TABLE card_relations (
    owner_id uuid NOT NULL,
    card_id  text NOT NULL,
    group_id uuid NOT NULL,
    PRIMARY KEY (owner_id, card_id, group_id),
    FOREIGN KEY (owner_id, card_id) REFERENCES cards (owner_id, id) ON DELETE CASCADE,
    FOREIGN KEY (owner_id, group_id) REFERENCES relation_groups (owner_id, id) ON DELETE CASCADE
);
CREATE INDEX card_relations_group_idx ON card_relations (owner_id, group_id);

-- 연락 기록. 연락 한 번에 한 줄, 날짜만 둔다. 번호는 폰이 만들어 보내므로 같은 기록을 다시 보내도 한 줄만 남는다.
-- 회의는 여기에 복사하지 않고 회의 기록에서 바로 센다(회의를 고치거나 지울 때 사본을 맞출 필요가 없다).
-- 공지(channel 'notice')는 남기되 마지막 연락일 계산에서 뺀다
CREATE TABLE contact_logs (
    id           uuid PRIMARY KEY,
    owner_id     uuid NOT NULL,
    card_id      text NOT NULL,
    contacted_on date NOT NULL,
    channel      text NOT NULL CHECK (channel IN ('call', 'sms', 'email', 'kakao', 'meet', 'other', 'notice')),
    source       text NOT NULL CHECK (source IN ('button', 'manual', 'notice')),
    created_at   timestamptz NOT NULL,
    CHECK ((channel = 'notice') = (source = 'notice')),
    FOREIGN KEY (owner_id, card_id) REFERENCES cards (owner_id, id) ON DELETE CASCADE
);
CREATE INDEX contact_logs_owner_card_idx ON contact_logs (owner_id, card_id, contacted_on DESC);

-- 사람별 알림 설정. 기본값과 다르게 정한 명함만 줄이 있다
CREATE TABLE relation_settings (
    owner_id      uuid    NOT NULL,
    card_id       text    NOT NULL,
    interval_days integer CHECK (interval_days BETWEEN 1 AND 3650),  -- 비면 분류·기본값을 따른다
    notify        text    NOT NULL DEFAULT 'follow' CHECK (notify IN ('follow', 'on', 'off')),
    snooze_until  date,                                              -- [1주 뒤 다시]: 이 날까지 알리지 않음
    PRIMARY KEY (owner_id, card_id),
    FOREIGN KEY (owner_id, card_id) REFERENCES cards (owner_id, id) ON DELETE CASCADE
);
