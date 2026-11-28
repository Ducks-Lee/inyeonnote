# PostgreSQL과 동시 요청

## 이 프로젝트에서 어디에 쓰나

사용자, 명함, 회의 기록, 교환, 사용량을 PostgreSQL에 저장한다. 특히 무료 한도 차감과 교환 확정은 동시에 요청이 와도 정확히 한 번만 처리되어야 한다.

## 핵심 개념

1. **표와 연결**: 명함 표는 사용자 번호를 갖고, 회의 참석자 표는 회의 번호와 명함 번호를 갖는다. 이렇게 번호로 연결된 자료를 다루는 데 강하다.
2. **트랜잭션**: 여러 작업을 "모두 되거나 모두 안 되게" 묶는다. 명함 저장과 사용량 기록을 함께 묶는 식이다.
3. **확인과 차감을 따로 하면 생기는 문제**: 남은 한도가 1인데 요청 두 개가 동시에 "남은 한도 확인 → 1 → 통과"를 하면 둘 다 통과한다.
4. **조건부 UPDATE 한 번으로 해결**: 확인과 차감을 한 문장으로 하면, 같은 줄을 동시에 고치려는 요청은 데이터베이스가 하나씩 처리한다. 바뀐 줄이 없으면 한도 초과다.
5. **고유 제약**: 같은 요청 고유 번호를 두 번 넣으면 데이터베이스가 거절하게 해서 중복 처리를 막는다.

## 코드 예시

사용량 표. `ON CONFLICT (user_id, day)`를 쓰려면 두 열에 고유 제약(여기서는 기본 키)이 있어야 한다.

```sql
CREATE TABLE usage (
    user_id BIGINT NOT NULL,
    day     DATE   NOT NULL,
    count   INT    NOT NULL,
    PRIMARY KEY (user_id, day)
);
```

무료 한도를 확인하면서 동시에 한 번 차감한다. 하루 한도가 20이라고 가정한 예다. 실제 한도 수치는 아직 정하지 않았다.

```sql
-- 오늘 줄이 없으면 만들고, 있으면 한도 안에서만 1 늘린다
INSERT INTO usage (user_id, day, count)
VALUES ($1, $2, 1)          -- $2: 서버가 정한 시간대 기준의 오늘 날짜
ON CONFLICT (user_id, day)
DO UPDATE SET count = usage.count + 1
WHERE usage.count < 20
RETURNING count;
-- 돌아온 줄이 없으면 한도 초과
```

날짜는 서버가 정한 시간대로 계산해 넘긴다. `CURRENT_DATE`는 데이터베이스 연결의 시간대를 따라서 자정 기준이 어긋날 수 있다.

같은 요청을 두 번 처리하지 않게 하는 표:

```sql
CREATE TABLE processed_request (
    request_id UUID PRIMARY KEY,
    user_id    BIGINT NOT NULL,
    result     JSONB
);
```

요청 번호 기록과 한도 차감은 한 트랜잭션으로 묶는다. 순서는 ① 요청 번호를 먼저 넣고 ② 이미 있으면(고유 제약 위반) 저장된 결과를 돌려주고 차감하지 않으며 ③ 처음이면 차감한다. 차감을 먼저 하면 응답이 끊겨 다시 보낸 요청이 두 번 차감된다.

이 예시는 사용자별 하루 한도만 다룬다. 월 한도와 운영 전체 하루 예산 상한도 같은 방식으로 센다.

## 더 볼 공식 문서

- [PostgreSQL 자습서](https://www.postgresql.org/docs/current/tutorial.html)
- [INSERT … ON CONFLICT](https://www.postgresql.org/docs/current/sql-insert.html)
- [트랜잭션](https://www.postgresql.org/docs/current/tutorial-transactions.html)
