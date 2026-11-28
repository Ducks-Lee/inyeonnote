-- 0016: 연락 기록에 수단·출처 "교환"(exchange)을 더한다. 명함 교환 모듈이 교환을 마치면 인맥 관리 창구(record_exchange)로 남긴다.
-- (0015는 다른 작업이 쓰기로 해 두어 비워 둔다)
ALTER TABLE contact_logs DROP CONSTRAINT contact_logs_channel_check;
ALTER TABLE contact_logs DROP CONSTRAINT contact_logs_source_check;
ALTER TABLE contact_logs ADD CONSTRAINT contact_logs_channel_check
    CHECK (channel IN ('call', 'sms', 'email', 'kakao', 'meet', 'other', 'notice', 'exchange'));
ALTER TABLE contact_logs ADD CONSTRAINT contact_logs_source_check
    CHECK (source IN ('button', 'manual', 'notice', 'exchange'));
ALTER TABLE contact_logs ADD CONSTRAINT contact_logs_exchange_pair_check
    CHECK ((channel = 'exchange') = (source = 'exchange'));
