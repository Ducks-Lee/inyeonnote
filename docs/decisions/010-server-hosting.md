# 010. 서버를 올릴 곳

- 상태: 제안 (2026-11-28)
- 추천: Google Cloud Run + Cloud SQL for PostgreSQL, 둘 다 서울 리전. 서울 월 총액 견적과 시험 배포를 거쳐 확정한다.

## 무엇을 고르나

- 서버는 FastAPI(uvicorn)이고 DB는 PostgreSQL이다. 개발 환경은 18이다. 운영에서 18은 필수가 아니라 선호로 둔다. 17만 되는 곳이면 지금 SQL과 저장소 테스트를 17에서 돌려 보고 허용한다.
- 사용자는 한국에 있다. 서울이나 가까운 리전이 좋다.
- 1인 운영, 초기 사용자 적음. 비용을 줄이되 DB는 관리형(백업과 복구를 대신 해 주는 서비스)을 쓴다.
- 배포 때 서버를 켜기 전에 DB 구조 변경(새 표나 열을 적용하는 작업)을 실행해야 한다.
- 비밀값(DB 비밀번호, AI 서비스 키) 보관과 HTTPS가 필요하다.

## 후보 비교

2026-11-28에 확인한 공식 자료 기준이다. 숫자를 확인하지 못한 곳은 "확인 필요"로 적었다.

| 후보 | 리전 | 최소 비용 | PostgreSQL 18 | 운영 부담 |
|---|---|---|---|---|
| Cloud Run + Cloud SQL (추천) | 서버와 DB 모두 서울 | ① DB: 가장 작은 공유형(Enterprise 에디션)이 미국 리전 인스턴스 요금으로 월 약 8달러. 서울 총액은 확인 필요<br>② 서버: 서울은 요금이 높은 등급이고, 무료 구간은 낮은 등급 금액 기준이라 0원이라고 단정할 수 없음 | 정식 지원. 18로 만들면 기본 에디션이 비싼 Enterprise Plus라서 Enterprise로 지정해야 함 | 낮음. 백업, 비밀값 보관, HTTPS 주소 기본 제공 |
| AWS EC2 + RDS for PostgreSQL | 서울 | 확인 필요 | RDS 서울에서 지원 | 중간. 서버는 직접 관리 |
| Cloud Run + Neon (DB만) | ① 서버: 서울<br>② DB: 싱가포르 | DB 무료 플랜 있음 | 지원 | 낮음. 쿼리마다 서울과 싱가포르 사이 왕복이 붙고, DB가 잠들면 첫 연결이 늦음 |
| Cloud Run + Supabase (DB만) | 서울 | 무료 플랜은 1주 동안 안 쓰면 멈춤. 유료는 월 25달러부터 | 확인 필요 | 낮음. 구조 변경은 직접 연결이나 세션 방식으로 실행해야 함 |
| Render | 싱가포르 | 유료 서버 월 7달러부터. 무료 DB는 30일 뒤 만료되고 백업 없음 | 기본값 | 낮음 |
| Railway | 싱가포르(Hobby에서도 선택 가능) | Hobby 월 5달러 | 확인 필요 | 중간. DB가 컨테이너 방식이라 백업과 업그레이드를 따로 챙겨야 함 |
| Fly.io | 도쿄 | 관리형 DB 기본 요금 월 38달러. 저장 공간과 서버 비용 별도 | 확인 필요 | 중간 |
| 네이버 클라우드(NCP) | 서울 | 확인 필요 | 17까지 확인. 18은 확인 필요 | 중간 |
| AWS Lightsail | 서울 | 확인 필요 | 지원 안 함(16까지) | 중간 |
| 작은 VPS에 직접 설치 | 업체에 따라 서울 | 서버 요금은 싸지만 백업·복구에 드는 시간까지 따지면 확인 필요 | 직접 설치 | 높음. 백업, 보안 패치, 인증서를 직접 관리 |

출처: [Cloud Run 리전](https://docs.cloud.google.com/run/docs/locations), [Cloud Run 가격](https://cloud.google.com/run/pricing), [Cloud SQL 리전](https://docs.cloud.google.com/sql/docs/postgres/locations), [Cloud SQL 지원 버전](https://docs.cloud.google.com/sql/docs/postgres/db-versions), [Cloud SQL 에디션](https://docs.cloud.google.com/sql/docs/postgres/choose-edition), [Cloud SQL 가격](https://cloud.google.com/sql/pricing), [RDS 리전별 지원](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.RDS_Fea_Regions_DB-eng.Feature.MultiAZDBClusters.html), [Neon 리전](https://neon.com/docs/introduction/regions), [Neon 절전](https://neon.com/docs/introduction/scale-to-zero), [Supabase 리전](https://supabase.com/docs/guides/platform/regions), [Supabase 연결 방식](https://supabase.com/docs/guides/database/connecting-to-postgres), [Render DB](https://render.com/docs/postgresql-creating-connecting), [Render 무료 플랜](https://render.com/docs/free), [Railway 리전](https://docs.railway.com/platform/railway-metal), [Railway PostgreSQL](https://docs.railway.com/databases/postgresql), [Fly.io 관리형 DB](https://fly.io/mpg/), [NCP 변경 기록](https://guide.ncloud-docs.com/docs/clouddbforpostgresql-releasenote), [Lightsail DB](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-choosing-a-database.html)

## 추천안과 이유

Cloud Run과 Cloud SQL(Enterprise 에디션, 공유형, 단일 영역)을 서울 리전에 둔다.

- 서버와 DB가 같은 서울 리전이라 쿼리마다 붙는 왕복이 짧다.
- PostgreSQL 18을 정식 지원해 개발 환경과 판이 같다.
- 백업, 비밀값 보관, HTTPS 주소를 기본으로 줘서 1인 운영에 맞다.
- 같은 구글 클라우드 프로젝트를 로그인과 함께 쓰면 관리가 한곳에 모인다. 다만 로그인은 서버가 토큰을 직접 검증하는 방식이라, 이것이 호스팅을 고를 결정적인 이유는 아니다.
- 가장 작은 공유형 DB는 Cloud SQL 가용성 보장에서 빠진다. 초기에는 감수한다.

## 배포 방법

1. 서버 이미지에 SQL 파일을 함께 넣는다.
2. 서울 Cloud Run 작업(job)으로 `python -m namecard_server.shared.migrate`를 실행하고, 성공한 뒤에만 새 판으로 요청을 넘긴다. 실패하면 넘기지 않는다.
3. 새 판으로 넘어가는 동안 이전 판도 돌기 때문에, DB 구조 변경은 이전 판과 새 판 모두에서 동작하게 만든다(예: 열을 지우기 전에 먼저 안 쓰게 바꾼다).

## 배포 전에 고칠 것

지금 코드는 운영 배포를 바로 검증할 수 없는 상태다.
- 상태 확인 주소(`/health`)가 DB를 확인하지 않는다.
- DB 주소가 빠지면 서버가 메모리 저장소로 시작한다. 운영에서는 시작을 실패하게 해야 한다.
- 운영 환경에서는 로그인이 아직 없어 보호된 요청이 모두 거절된다. 앱 릴리스 빌드의 서버 주소도 비어 있다.
- 컨테이너가 Cloud Run이 주는 포트(`PORT`)로 떠야 한다.

## 시험 배포에서 잴 것

- 서울 리전 월 총액(DB 인스턴스, 저장 공간, 백업, 네트워크, 서버, 구조 변경 작업)
- 한국에서 잰 응답 시간. 서버가 잠든 뒤의 첫 요청과 반복 요청을 나눠 잰다.
- 동시 요청 때 DB 연결 수. 지금 연결 풀은 서버 프로세스마다 최대 10개다.
- 백업에서 복원하는 데 걸린 시간
- 로그인, 쓰기, 읽기가 실제로 되는지

## 감수하는 단점

- 요청이 없으면 서버가 0대로 줄어 첫 요청이 늦다. 사용자가 늘면 1대를 늘 켜 두는 설정을 검토한다.
- 구글 클라우드에 묶인다. 서버는 일반 컨테이너이고 DB는 표준 PostgreSQL이라 옮길 수는 있다.

## 정해야 할 것

1. **Cloud Run + Cloud SQL, 서울 (추천)**: 같은 리전이라 쿼리 왕복이 짧고, 관리형 백업과 HTTPS를 기본으로 받는다. 월 총액은 견적 뒤에 확정한다.
2. Cloud Run + Neon 무료 DB: 초기 DB 비용이 0원에 가깝다. 대신 쿼리마다 싱가포르 왕복이 붙고 첫 연결이 늦다.
3. AWS EC2 + RDS, 서울: 관리형 DB와 서울 리전을 모두 갖췄지만 서버를 직접 관리해야 한다.

## 다시 검토할 조건

- 사용자가 늘어 DB를 키워야 할 때 가격을 다시 비교한다.
- 시험 배포에서 잰 월 총액이나 응답 시간이 예상과 크게 다르면 2번이나 3번을 다시 본다.
