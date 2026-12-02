# 010. 서버를 올릴 곳

- 상태: 확정 (2026-11-28). 국내 클라우드는 이번 비교에서 뺀다
- 추천: Google Cloud Run + Cloud SQL for PostgreSQL, 둘 다 서울 리전. 최소 구성 예상 월 12.2달러(약 16,300원). 사용자가 승인하면 확정하고, 앱 서버와 DB의 실제 배포는 비공개 테스트 직전에 처음 한다.
- 2순위: Azure Container Apps + Azure Database for PostgreSQL 유연한 서버, 둘 다 한국 중부 리전. 예상 월 23.2달러(약 30,900원).

## 배경

앱 서버와 DB는 비공개 테스트 직전에 클라우드에 처음 올리고, 그때 실제 환경에서 통합 시험을 한다. 그 전까지 개발과 시험은 모두 내 PC(로컬)에서 하므로, 개발 기간에 앱 서버와 DB를 올려 두는 비용은 0원이다. 그래서 후보는 "운영을 시작한 뒤의 월 비용"과 "그 시점에 처음 배포하기 쉬운가"로 비교한다.

음성 인식 서비스를 고르는 시험([결정 기록 009](009-speech-to-text.md))은 이와 따로 본다.

- 이 시험도 내 PC의 서버에서 하지만, 서비스마다 외부 계정이 필요하고 일부는 녹음을 올려 둘 임시 저장소(AWS는 S3, CLOVA는 결과를 받을 Object Storage)를 요구한다.
- 이 계정과 저장소는 시험 때 만들고, 시험이 끝나면 지운다.
- 비용은 009의 시험 비용에 넣는다.

서버는 FastAPI(uvicorn) 컨테이너이고 DB는 PostgreSQL이다. 1인 운영이고 초기 사용자는 적다.

꼭 필요한 조건:
- DB는 관리형(백업과 복구를 대신 해 주는 서비스)이고 PostgreSQL 17 이상이다. 17만 되는 곳이면 지금 SQL과 저장소 테스트를 17에서 돌려 보고 허용한다.
- 컨테이너로 배포하고 HTTPS 주소를 쓸 수 있다.
- 비밀값(DB 비밀번호, AI 서비스 키)을 코드 밖에 보관한다.
- 배포 때 새 서버를 켜기 전에 DB 구조 변경(새 표나 열을 적용하는 작업)을 실행할 수 있다.

있으면 좋은 조건:
- 서울 리전. 없으면 도쿄·싱가포르 순이다. 사용자가 한국에 있기 때문이다.
- PostgreSQL 18. 개발 환경과 판이 같아진다.
- 녹음을 잠시 올려 둘 객체 저장소(파일 저장 서비스)가 같은 곳에 있다. 회의 녹음은 최대 3시간이고([결정 기록 009](009-speech-to-text.md)), 3시간 파일은 압축해도 약 43MB다.
- 서버와 DB를 한 업체에서 쓴다. 청구와 장애 확인 창구가 하나로 모인다.

## 후보 비교

### 확인 방법

- 가격과 기능은 2026-11-28에 공식 페이지와 공식 가격 자료(AWS 가격 목록 API, Azure 소매 가격 API)를 직접 열어 확인했다. 열 수 없었던 것만 "확인 필요"로 적었다.
- 월 비용은 한 달을 730시간으로 계산했다. 요청이 아주 적은 초기 상태를 가정하고, 네트워크 전송 요금과 녹음 변환 작업을 돌리는 비용은 뺐다. DB 저장 공간은 각 서비스의 최소 크기(Cloud SQL 10GB로 가정, Azure 32GiB, RDS 20GB, Render 1GB로 가정)를 넣었다.
- 원화는 1달러 = 1,334.9원, 1유로 = 1,462.65원(유럽중앙은행 기준 환율, 2026-11-27 고시)으로 환산했다. 출처: [Frankfurter 환율 API](https://api.frankfurter.app/2026-11-27?from=USD&to=KRW,EUR)

### 표 1. 리전, 판, 비용

| 후보 | 가까운 리전 | PostgreSQL 18 | 최소 구성 월 비용 | 무료 구간 | 잠자기와 첫 요청 지연 |
|---|---|---|---|---|---|
| **Cloud Run + Cloud SQL (추천)** | 서버와 DB 모두 서울 | 지원(새로 만들 때 기본 판) | 약 12.2달러(16,300원)<br>① DB 가장 작은 공유형 10.001달러<br>② SSD 10GB 2.21달러<br>③ 서버는 무료 구간 안이면 0원 | 서버만. 매달 약 6달러어치(아래 설명) | 서버는 요청이 없으면 0대로 줄어 첫 요청이 늦다. DB는 잠들지 않는다 |
| **Azure Container Apps + PostgreSQL 유연한 서버 (2순위)** | 모두 한국 중부 | 지원(미리보기 표시 없음) | 약 23.2달러(30,900원)<br>① DB B1ms 18.98달러<br>② DB 저장 32GiB 4.19달러<br>③ 서버는 매달 무료로 주는 사용량 안이면 0원 | 서버만. 매달 180,000 vCPU-초, 360,000 GiB-초, 요청 200만 건 | 서버는 0대로 줄 수 있다. DB는 잠들지 않는다 |
| AWS EC2 + RDS | 모두 서울 | RDS 지원(18.7까지 확인) | 약 32.8달러(43,800원)<br>① EC2 t4g.micro 7.59달러<br>② EC2 디스크 8GB 0.73달러<br>③ 공인 IPv4 3.65달러<br>④ RDS db.t4g.micro 18.25달러<br>⑤ RDS 저장 20GB 2.62달러 | 신규 계정에 6개월 동안 최대 200달러 크레딧 | 없음. 늘 켜져 있다 |
| AWS ECS Fargate + RDS | 모두 서울 | RDS 지원 | 약 51.3달러(68,500원)<br>① 0.25 vCPU·0.5GB 상시 10.36달러<br>② 부하 분산기 16.43달러(사용량 요금 별도)<br>③ 공인 IPv4 3.65달러<br>④ RDS 20.87달러 | 위와 같음 | 없음 |
| AWS App Runner | 서울 없음(도쿄가 가장 가까움) | RDS와 조합 | 해당 없음 | 해당 없음 | 신규 고객을 받지 않는다. AWS는 대신 ECS Express Mode를 권한다 |
| AWS ECS Express Mode + RDS | 확인 필요 | RDS 지원 | 확인 필요 | 위와 같음 | 확인 필요. App Runner 대신 AWS가 권하는 방식이라 견적 대상에 넣어야 하지만 이번에 가격을 확인하지 못했다 |
| Cloud Run + AlloyDB | 확인 필요 | 확인 필요 | 확인 필요 | 확인 필요 | 구글의 고성능 PostgreSQL 호환 DB. 이번에 확인하지 못했다 |
| Oracle Cloud 유료 관리형 PostgreSQL | 확인 필요 | 확인 필요 | 확인 필요 | 무료 대상 아님 | 이번에 확인하지 못했다 |
| AWS Aurora Serverless v2 (DB만) | 서울 | 확인 필요 | 용량 1단위(ACU)당 시간 0.20달러. 0.5단위를 늘 켜 두면 월 73달러. 저장 요금 별도 | 위와 같음 | 최소 0단위로 두면 쉬다가 다시 켜질 때 보통 약 15초 걸린다 |
| AWS Lightsail | 서울 | 지원 안 함(16까지) | 약 19.6달러(26,200원)<br>① 서버 0.5GB 4.91달러<br>② 관리형 DB 1GB 14.72달러 | 확인 필요 | 없음 |
| Supabase (DB만) + Cloud Run | 서울 | 15·17 확인. 18은 확인 필요 | ① 무료 플랜 0원<br>② Pro 월 25달러(33,400원). 소형 DB 1대분 크레딧 10달러 포함 | DB 500MB, 파일 1GB | 무료 플랜은 1주 동안 안 쓰면 일시정지 |
| Neon (DB만) + Cloud Run | 싱가포르(서울·도쿄 없음) | 지원(새 프로젝트 기본 판) | ① 무료 0원<br>② 유료는 쓴 만큼. 컴퓨트 1단위-시간 0.106달러, 저장 GB당 0.35달러 | 프로젝트당 컴퓨트 100단위-시간, 저장 1GB, 복원 가능 기간 6시간 | 5분 동안 안 쓰면 DB가 멈춘다(무료는 끌 수 없음) |
| Crunchy Bridge (DB만) | 확인 필요 | 확인 필요 | 월 10달러부터. 백업 포함 | 없음 | 확인 필요 |
| Render | 싱가포르 | 지원(기본 판) | 약 13.3달러(17,800원)<br>① 서버 0.5 CPU 7달러<br>② DB 256MB 6달러<br>③ DB 저장 GB당 0.30달러(1GB로 가정) | 서버·DB 무료 플랜. 무료 DB는 30일 뒤 만료 | 무료 서버는 15분 동안 요청이 없으면 멈추고, 다시 켜지는 데 약 1분 |
| Railway | 싱가포르 | 확인 필요 | Hobby 월 최소 5달러(6,700원). 5달러어치 사용량 포함, 넘으면 쓴 만큼 | 첫 30일 5달러 크레딧 | 확인 필요 |
| Fly.io | 도쿄, 싱가포르 | 지원 안 함(16·17 중 선택) | 약 7.7달러(10,300원)<br>① 서버 512MB 3.69달러<br>② DB Developer 4달러(256MB, 저장 5GB까지) | 개인 조직은 매달 5달러어치 무료 | 자동 정지를 켜면 쉬는 동안 멈춘다 |
| Koyeb | 도쿄·싱가포르(DB는 싱가포르만) | 지원 안 함(17까지, 페이지 안에서도 14–16과 14–17이 엇갈림) | 유료 DB 최소 29.76달러(39,700원)에 서버 비용 별도 | DB 무료 1GB, 컴퓨트 월 5시간 | 무료 DB는 5분 뒤 잠든다 |
| DigitalOcean App Platform + 관리형 PostgreSQL | 싱가포르 | 확인 필요 | 약 20.2달러(26,900원)<br>① 서버 5달러<br>② DB 15.15달러 | 정적 사이트만 무료 | 확인 필요 |
| Heroku | 미국·유럽만(도쿄는 전용 공간 상품만) | 지원(기본 판) | 약 12달러(16,000원)<br>① 서버 Basic 7달러<br>② DB Essential-0 5달러(1GB) | 없음 | Eco 서버(월 5달러)는 30분 쉬면 잠든다. Basic은 늘 켜짐 |
| Vercel (파이썬 함수) | 서울 있음 | DB 별도 | DB 별도 | 있음(Hobby) | 함수 방식이라 요청마다 켜진다 |
| Netlify | 확인 필요 | DB 별도 | 해당 없음 | 해당 없음 | 공식 문서에서 파이썬 함수 지원을 확인하지 못했다 |
| 네이버 클라우드(NCP) | 서울 | 지원 안 함(17.11까지) | 약 186,600원(139.8달러)<br>① DB 가장 작은 사양(2vCPU 4GB) 115,340원<br>② DB 저장 10GB 1,168원<br>③ 서버(2vCPU 4GB) 70,080원 | ① 신규 10만 원 크레딧(3개월)<br>② 작은 서버 1대 1년 무료(Classic 환경) | 서버리스 컨테이너가 없다. 서버는 늘 켜져 있다 |
| NHN Cloud | 서울 | 지원 안 함(17.10까지) | 약 82,100원(61.5달러)<br>① DB 1vCPU 2GB 56,940원<br>② DB 저장 10GB 1,168원<br>③ 서버 1vCPU 1GB 17,520원<br>④ 공인 IP 4,088원<br>⑤ 서버 디스크 20GB로 가정 2,336원 | 결제 수단 등록 시 무료 크레딧. 금액과 기간은 확인 필요 | 서버리스 컨테이너(NCS)가 있다. 0대로 줄어드는지는 확인 필요. 1vCPU 1GB를 늘 켜 두면 월 약 46,800원 |
| KT Cloud | 서울 | 확인 필요(상품 페이지에 판 표시 없음) | 약 77,450원(58.0달러)<br>① DB 1vCore 2GB 50,750원<br>② DB 저장 10GB 1,400원<br>③ 백업용 볼륨 20GB 2,800원<br>④ 서버 1vCore 1GB 22,500원 | 50만 원 쿠폰(90일, 가입 1개월 안에 신청) | 서버리스 컨테이너가 없다. 서버는 늘 켜져 있다 |
| Oracle Cloud 무료 구간 | 춘천 | 관리형 PostgreSQL은 무료 대상이 아님. 직접 설치 | 0원 | Ampere A1 월 1,500 OCPU-시간, 9,000GB-시간(2 OCPU·12GB) | 7일 동안 사용률이 낮으면 회수될 수 있다 |
| 작은 VPS 직접 운영 | ① Hetzner: 싱가포르<br>② Vultr: 서울은 확인 필요<br>③ Lightsail: 서울 | 직접 설치 | ① Hetzner 7.99유로(11,700원). 백업 +20%<br>② Vultr 1GB 5달러(6,700원). 백업 +20%<br>③ Lightsail 0.5GB 4.91달러 | 없음 | 없음 |

Cloud Run 무료 구간: 서울은 요금이 높은 2등급 리전이다. 무료 구간은 사용량이 아니라 "1등급(미국 아이오와) 요금으로 계산한 금액"만큼 깎아 준다.

- 그 금액은 매달 약 6.02달러다(CPU 180,000 vCPU-초 4.32달러, 메모리 360,000 GiB-초 0.90달러, 요청 200만 건 0.80달러).
- 서울 단가는 vCPU-초 0.0000336달러, GiB-초 0.0000035달러, 요청 100만 건당 0.40달러라서, 서울에서 같은 양을 쓰면 8.11달러가 되고 할인 뒤 약 2.09달러가 청구된다.
- 초기 사용량은 이보다 훨씬 적다고 보고 서버 비용을 0원으로 잡았다.

### 표 2. 운영

| 후보 | 백업·복구 | 비밀값·HTTPS | 배포와 DB 구조 변경 실행 | 녹음 임시 저장소 | 1인 운영 부담과 이전 쉬움 |
|---|---|---|---|---|---|
| **Cloud Run + Cloud SQL** | ① 자동 백업, 보관 1–365개 설정<br>② 시점 복구(원하는 시각의 상태로 되돌리기) 지원. 자동 백업이 켜져 있어야 한다<br>③ 백업 GB당 월 0.104달러 | ① Secret Manager: 비밀값 6개, 조회 월 1만 회 무료<br>② Cloud Run 기본 HTTPS 주소 | ① 컨테이너 이미지 배포<br>② Cloud Run 작업(job)으로 구조 변경 실행. 작업 최대 실행 168시간 | Cloud Storage 서울 GB당 월 0.023달러. 지운 파일을 기본 7일 보관하므로 0일로 바꿔야 즉시 삭제가 된다 | ① 낮음<br>② 일반 컨테이너와 표준 PostgreSQL이라 옮기기 쉽다 |
| **Azure Container Apps + 유연한 서버** | ① 자동 백업<br>② 백업 저장 GB당 월 0.095달러 | 비밀값 기능과 기본 HTTPS 주소(이번에 원문 대조 안 함) | ① 컨테이너 배포<br>② 일회성 작업 실행 방법은 확인 필요 | Azure Blob 저장소(가격 확인 필요) | ① 낮음<br>② 옮기기 쉽다 |
| AWS EC2 + RDS | RDS 자동 백업. 백업 저장 GB당 월 0.095달러(무료 할당 초과분) | ① 비밀값은 AWS 관리 서비스 따로 설정<br>② HTTPS 인증서는 직접 설정 | 서버에서 직접 실행 | S3 서울 GB당 월 0.025달러 | ① 중간: 서버 보안 패치를 직접 한다<br>② 옮기기 쉽다 |
| AWS ECS Fargate + RDS | 위와 같음 | 부하 분산기에 인증서 설정 | 일회성 작업(task)으로 실행 | S3 | ① 중간: 설정할 것이 많다<br>② 옮기기 쉽다 |
| AWS Lightsail | 관리형 DB 백업 | 직접 설정 | 직접 실행 | Lightsail 버킷 | ① 중간<br>② DB가 16에 머문다 |
| Supabase / Neon / Crunchy Bridge + Cloud Run | ① Supabase Pro: 매일 백업 7일 보관<br>② Neon 무료: 6시간 안으로 복원<br>③ Crunchy: 매일 백업과 시점 복구 포함 | 서버 쪽은 Cloud Run과 같다 | Cloud Run 작업 | Cloud Storage 또는 Supabase Storage | ① 낮음. 다만 업체가 둘로 늘어 청구와 장애 확인 창구가 둘이다<br>② Neon은 쿼리마다 서울과 싱가포르 사이 왕복이 붙는다 |
| Render | 유료 DB에 시점 복구 포함 | 기본 제공(이번에 원문 대조 안 함) | 배포 전 명령 기능은 확인 필요 | 확인 필요 | ① 낮음<br>② 싱가포르 왕복이 붙는다 |
| Railway | 볼륨 백업: 매일(6일 보관), 매주(27일), 매달(89일). 같은 프로젝트 안에서만 복원 | 기본 제공(원문 대조 안 함) | 확인 필요 | 객체 저장소 GB당 월 0.015달러 | ① 중간: DB는 Railway가 유지하는 단일 서버이고, 장애 조치와 시점 복구는 따로 켜야 한다<br>② 옮기기 쉽다 |
| Fly.io | 관리형 DB에 백업과 고가용성 포함 | 기본 제공(원문 대조 안 함) | 확인 필요 | 외부 업체(Tigris)를 통해 제공 | ① 중간: DB Developer 플랜은 지원 창구가 없다<br>② 18로 올리려면 새 DB를 만들고 옮겨야 한다 |
| Koyeb, DigitalOcean, Heroku | 확인 필요 | 기본 제공(원문 대조 안 함) | 확인 필요 | ① DigitalOcean Spaces 월 5달러(싱가포르)<br>② 나머지는 확인 필요 | 리전이 멀거나(Heroku는 미국·유럽) 비용이 높다 |
| Vercel | DB 별도 | 기본 제공 | 해당 없음 | 별도 | 맞지 않음: 요청 본문 기본 4.5MB, 실행 최대 300초(Hobby)라 녹음 업로드와 긴 작업에 맞지 않는다 |
| 국내 클라우드(NCP, NHN, KT) | ① NCP: 하루 1번, 1–30일 보관, 백업 GB당 월 100원<br>② NHN: 최대 730일 보관, DB 저장 용량까지 무료<br>③ KT: 하루 1번, 1–30일 보관 | 확인 필요 | 서버(가상 머신)에서 직접 실행. NHN은 NCS 작업으로 가능한지 확인 필요 | 객체 저장소 GB당 월 28–30원(세 곳 비슷) | ① 중간: 서버 보안 패치를 직접 한다(NHN NCS 제외)<br>② 세 곳 모두 개인(사업자 없음) 가입 가능 여부는 확인 필요 |
| Oracle 무료, VPS 직접 운영 | 직접 설정 | 직접 설정 | 직접 실행 | ① Hetzner 객체 저장소는 유럽에만 있음<br>② 나머지는 확인 필요 | ① 높음: 백업, 보안 패치, 인증서, DB 업그레이드를 모두 직접 한다<br>② Oracle 무료 서버는 회수될 수 있다 |

### 출처

- Google: [Cloud Run 가격](https://cloud.google.com/run/pricing), [Cloud Run 한도](https://docs.cloud.google.com/run/quotas), [Cloud SQL 가격](https://cloud.google.com/sql/pricing), [Cloud SQL 지원 판](https://docs.cloud.google.com/sql/docs/postgres/db-versions), [Cloud SQL 에디션](https://docs.cloud.google.com/sql/docs/postgres/editions-intro), [Cloud SQL 백업](https://docs.cloud.google.com/sql/docs/postgres/backup-recovery/backups), [Cloud Storage 가격](https://cloud.google.com/storage/pricing), [Cloud Storage 지운 파일 보관](https://docs.cloud.google.com/storage/docs/soft-delete), [Secret Manager 가격](https://cloud.google.com/secret-manager/pricing)
- Azure: [소매 가격 API(한국 중부)](https://prices.azure.com/api/retail/prices), [Container Apps 가격](https://azure.microsoft.com/en-us/pricing/details/container-apps/), [PostgreSQL 지원 판](https://learn.microsoft.com/en-us/azure/postgresql/flexible-server/concepts-supported-versions), [PostgreSQL 저장 공간](https://learn.microsoft.com/en-us/azure/postgresql/flexible-server/concepts-storage)
- AWS: [가격 목록 API(서울)](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/index.json), [App Runner 신규 고객 중단](https://docs.aws.amazon.com/apprunner/latest/dg/apprunner-availability-change.html), [RDS PostgreSQL 판](https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-versions.html), [Aurora 0단위 자동 일시정지](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html), [Lightsail DB 판](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-choosing-a-database.html), [공인 IPv4 요금](https://aws.amazon.com/vpc/pricing/), [프리 티어](https://aws.amazon.com/free/)
- DB 전용: [Supabase 가격](https://supabase.com/pricing), [Supabase 리전](https://supabase.com/docs/guides/platform/regions), [Supabase 업그레이드](https://supabase.com/docs/guides/platform/upgrading), [Neon 가격](https://neon.com/pricing), [Neon 리전](https://neon.com/docs/introduction/regions), [Neon 절전](https://neon.com/docs/introduction/scale-to-zero), [Neon 판 정책](https://neon.com/docs/postgresql/postgres-version-policy), [Crunchy Bridge 가격](https://www.crunchydata.com/pricing)
- 컨테이너 호스팅:
    - [Render 가격](https://render.com/pricing), [Render 리전](https://render.com/docs/regions), [Render DB](https://render.com/docs/postgresql-creating-connecting), [Render 무료 플랜](https://render.com/docs/free)
    - [Railway 가격](https://railway.com/pricing), [Railway 리전](https://docs.railway.com/reference/deployment-regions), [Railway PostgreSQL](https://docs.railway.com/databases/postgresql), [Railway 백업](https://docs.railway.com/reference/backups)
    - [Fly.io 가격](https://fly.io/docs/about/pricing/), [Fly.io 리전](https://fly.io/docs/reference/regions/), [Fly.io 관리형 DB](https://fly.io/docs/mpg/)
    - [Koyeb 가격](https://www.koyeb.com/pricing), [Koyeb 리전](https://www.koyeb.com/docs/reference/regions), [Koyeb DB](https://www.koyeb.com/docs/databases)
    - [DigitalOcean 앱 가격](https://www.digitalocean.com/pricing/app-platform), [DigitalOcean DB 가격](https://www.digitalocean.com/pricing/managed-databases), [DigitalOcean 리전](https://docs.digitalocean.com/platform/regional-availability/), [DigitalOcean Spaces](https://www.digitalocean.com/pricing/spaces-object-storage)
    - [Heroku 가격](https://www.heroku.com/pricing), [Heroku Postgres](https://elements.heroku.com/addons/heroku-postgresql), [Heroku 리전](https://devcenter.heroku.com/articles/regions), [Heroku Postgres 판](https://devcenter.heroku.com/articles/heroku-postgres-version-support)
    - [Vercel 파이썬](https://vercel.com/docs/functions/runtimes/python), [Vercel 함수 한도](https://vercel.com/docs/functions/limitations), [Vercel 리전](https://vercel.com/docs/edge-network/regions)
    - [Netlify 함수](https://docs.netlify.com/functions/overview/)
- 국내: 세 곳 모두 요금 페이지가 자바스크립트로만 보여 브라우저로 열어 확인했다.
    - [NCP PostgreSQL 요금](https://www.ncloud.com/product/database/cloudDbPostgresql#pricing), [NCP PostgreSQL 변경 기록](https://guide.ncloud-docs.com/docs/clouddbforpostgresql-releasenote), [NCP 서버 요금](https://www.ncloud.com/product/compute/server#pricing), [NCP 객체 저장소](https://www.ncloud.com/product/storage/objectStorage#pricing), [NCP 신규 크레딧](https://www.ncloud.com/main/creditEvent)
    - [NHN PostgreSQL 요금](https://www.nhncloud.com/kr/pricing?c=Database&s=RDS%20for%20PostgreSQL), [NHN Cloud PostgreSQL 엔진](https://docs.nhncloud.com/ko/Database/RDS%20for%20PostgreSQL/ko/db-engine/), [NHN 백업](https://docs.nhncloud.com/ko/Database/RDS%20for%20PostgreSQL/ko/backup-and-restore/), [NHN 서버 요금](https://www.nhncloud.com/kr/pricing/by-service?c=Compute&s=Instance), [NHN NCS 요금](https://www.nhncloud.com/kr/pricing/by-service?c=Container&s=NHN%20Container%20Service%20(NCS)), [NHN 객체 저장소](https://www.nhncloud.com/kr/pricing/by-service?c=Storage&s=Object%20Storage)
    - [KT PostgreSQL](https://cloud.kt.com/product/productDetail?prodId=P000000059), [KT 서버](https://cloud.kt.com/product/productDetail?prodId=P000000005), [KT 객체 저장소](https://cloud.kt.com/product/productDetail?prodId=P000000037), [KT 무료 체험](https://cloud.kt.com/free/)
- 기타: [Oracle 무료 자원](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm), [Hetzner Cloud](https://www.hetzner.com/cloud/), [Hetzner 위치](https://docs.hetzner.com/cloud/general/locations/), [Vultr 가격](https://www.vultr.com/pricing/)

### 무료 크레딧과 무료 기간

클라우드 가입은 첫 배포 직전에 한다. 그래서 "가입 후 몇 개월"짜리 혜택은 운영 초기에만 도움이 되고, 그 뒤 월 비용에는 영향이 없다. 비교는 혜택을 뺀 월 비용으로 했다.
- 기간 제한 없이 매달 주는 것: Cloud Run 무료 구간(매달 약 6달러어치), Azure Container Apps 매달 무료 사용량, Secret Manager 무료 범위, Fly.io 개인 조직 매달 5달러, Render·Neon·Supabase 무료 플랜(멈춤·만료 조건 있음)
- 기간이 정해진 것: AWS 신규 계정 6개월 동안 최대 200달러 크레딧, Railway 첫 30일 5달러, KT 50만 원 쿠폰(90일), NCP 10만 원 크레딧(3개월)과 작은 서버 1년 무료
- 국내 두 곳의 쿠폰은 비공개 테스트 3개월을 거의 덮을 만큼 크다. 하지만 그 뒤 월 비용이 추천안의 약 4.8배(KT)에서 11배(NCP)라, 쿠폰이 끝나면 차이가 계속 난다.
- AWS 계정을 음성 인식 시험(009) 때 먼저 만들면, AWS 크레딧 기간은 그때부터 흐른다. 서버를 AWS에 두지 않는 추천안에는 영향이 없다.

## 결정과 이유

추천은 Cloud Run과 Cloud SQL(Enterprise 에디션, 가장 작은 공유형, 단일 영역)을 서울 리전에 두는 것이다.

1. **견적을 확인한 조합 가운데, 꼭 필요한 조건과 있으면 좋은 조건(서울, 18, 한 업체)을 갖춘 곳 중 가장 싸다.**
    - 이 조건을 갖춘 곳은 Google, Azure, AWS(RDS) 세 곳이다. 다만 Azure는 "새 서버를 켜기 전에 DB 구조 변경 실행"을 어떻게 하는지 아직 확인하지 못했다.
    - 같은 기준(DB 최소 저장 공간 포함)으로 월 예상은 Google 12.2달러, Azure 23.2달러, AWS 32.8달러다.
2. **싱가포르 후보보다 가깝다.** Render(13.3달러)는 값이 비슷하고 18도 되지만, 서버와 DB가 싱가포르라 한국 사용자 요청마다 왕복이 길어진다.
3. **3시간 녹음 처리에 맞다.** 녹음은 서울 Cloud Storage에 바로 올리고, 긴 변환 작업은 Cloud Run 작업(최대 168시간)으로 돌릴 수 있다. 일반 요청은 최대 60분이고, 요청 본문은 HTTP/1 연결에서 32MiB가 한도라 녹음을 서버 요청으로 받지 않는다.
4. **1인 운영에 맞다.** 백업, 시점 복구, 비밀값 보관, HTTPS 주소를 기본으로 준다. 서버는 일반 컨테이너, DB는 표준 PostgreSQL이라 나중에 옮길 수 있다.

2순위 Azure는 같은 조건을 갖췄고 서버도 0대로 줄일 수 있다. 다만 같은 기준으로 약 1.9배(23.2달러 대 12.2달러) 비싸고, 일회성 작업으로 구조 변경을 실행하는 방법을 아직 확인하지 못했다.

빠진 이유:

- AWS: 서버를 직접 관리하거나(EC2), 부하 분산기 때문에 비싸다(Fargate). App Runner는 신규 고객을 받지 않고, Lightsail DB는 16까지만 된다. ECS Express Mode는 견적을 확인하지 못했다.
- Fly.io: 17까지 되지만 서울이 없고(도쿄), 4달러 DB는 지원 창구와 연결 풀이 없으며, 그 위 플랜은 월 38달러다.
- Koyeb: DB가 싱가포르에만 있고 유료 DB가 월 29.76달러부터다.
- 국내 클라우드(NCP, NHN, KT): NCP와 NHN은 서울에 17까지 있어 필수 조건은 맞는다(KT는 판 확인 필요).
    - 하지만 가장 작은 관리형 DB와 서버를 합친 월 비용이 KT 약 77,450원, NHN 약 82,100원, NCP 약 186,600원(부가세 별도)으로 추천안의 약 4.8배에서 11배다.
    - 가장 작은 DB 사양이 크고, 요청이 없을 때 0대로 줄어드는 서버가 없거나(NCP, KT) 확인되지 않았다(NHN).
    - 서버를 국내 업체에 두어야 할 이유가 생기면 KT와 NHN을 다시 본다.
- AlloyDB, Oracle 유료 관리형 DB: 이번에 확인하지 못했다.
- Supabase·Neon 같은 DB 전용 조합: 무료로 시작할 수 있지만, 무료 플랜은 멈추거나(Supabase 1주, Neon 5분) 리전이 멀다(Neon 싱가포르). 업체도 둘로 늘어난다.
- Heroku: 아시아 일반 리전이 없다. Vercel·Netlify: 긴 작업과 큰 업로드에 맞지 않는다.
- Oracle 무료, VPS 직접 운영: 돈은 가장 적게 들지만 백업과 보안을 모두 직접 해야 하고, Oracle 무료 서버는 회수될 수 있다.

## 배포 방법

1. 서버 이미지에 SQL 파일을 함께 넣는다.
2. 서울 Cloud Run 작업으로 `python -m namecard_server.shared.migrate`를 실행하고, 성공한 뒤에만 새 판으로 요청을 넘긴다. 실패하면 넘기지 않는다.
3. 구조 변경 실행기는 SQL 파일을 하나씩 따로 확정한다.
   - 그래서 두 번째 파일에서 실패하면 첫 번째 파일의 변경은 DB에 남은 채 이전 판 서버가 계속 돈다.
   - 이에 맞춰 ① 파일 하나하나가 이전 판 서버에서도 동작하게 만들고(예: 열을 지우기 전에 먼저 안 쓰게 바꾼다) ② 실패하면 원인을 고친 뒤 같은 작업을 다시 실행한다.
   - 이미 적용한 파일은 건너뛴다.
4. Cloud SQL은 만들 때 Enterprise 에디션을 직접 지정한다. PostgreSQL 16 이상은 지정하지 않으면 비싼 Enterprise Plus가 기본이고, 공유형은 Enterprise 에디션에만 있다. 자동 백업과 시점 복구도 이때 켠다.
5. DB 연결 수는 "프로세스당 최대 10개 × 프로세스 수 × 서버 대수"이고, 배포 중에는 이전 판과 새 판이 겹쳐 더 많아진다. 가장 작은 DB의 연결 한도 안에 들도록 서버 최대 대수를 정한다.
6. 녹음용 Cloud Storage 버킷은 서울에 만들고, 지운 파일 보관 기간을 0일로 둔다(기본 7일).
   - 수명 주기 규칙: `recordings/`로 시작하는 파일을 만든 지 2일 뒤 지운다. 서버 정리 작업(하루 지난 파일 삭제)이 멈춰도 녹음이 남지 않게 하는 두 번째 안전장치다.
   - 앱이 서명 주소로 직접 올리므로, 버킷의 CORS 설정은 필요 없다(브라우저가 아니라 앱이 보낸다).
   - 서버 실행 서비스 계정에 ① 이 버킷의 "저장소 개체 관리자" 권한 ② 자기 자신에 대한 "서비스 계정 토큰 생성자" 권한(서명 주소를 비밀 키 없이 만들 때 필요)을 준다.

## 배포 전에 고칠 것

지금 코드는 운영 배포를 바로 검증할 수 없는 상태다.
- 상태 확인 주소(`/health`)가 DB를 확인하지 않는다.
- DB 주소가 빠지면 서버가 메모리 저장소로 시작한다. 운영에서는 시작을 실패하게 해야 한다.
- 서버의 구글 로그인 주소는 있지만, 운영 환경에 구글 클라이언트 ID를 설정하지 않으면 "지금은 로그인할 수 없음"을 돌려준다. 운영 설정에 클라이언트 ID를 넣고, 앱에서 로그인과 토큰 전송을 붙여야 한다. 앱 릴리스 빌드의 서버 주소도 비어 있다.
- 저장소에 컨테이너 설정 파일(Dockerfile)이 아직 없다. 컨테이너는 `0.0.0.0`과 Cloud Run이 주는 포트(`PORT`)로 떠야 한다.
- 서버 실행 계정에 Cloud SQL 접속 권한과 비밀값 읽기 권한을 준다.
- 녹음 업로드: 서명 주소로 저장소에 바로 올리는 방식은 구현했다. 운영 설정에 다음을 넣는다. 실제 버킷에서 서명 주소로 올려 보는 확인은 아직 하지 않았다.
  - `NAMECARD_RECORDING_STORAGE=gcs`
  - `NAMECARD_RECORDING_BUCKET`: 녹음 버킷 이름
  - `NAMECARD_RECORDING_SIGNER_EMAIL`: 서버 실행 서비스 계정 주소
  - `NAMECARD_RECORDING_DIR`: 처리 중에 녹음 한 건을 잠깐 둘 폴더(예: `/tmp/recordings`)
- 요청 횟수 제한: `NAMECARD_TRUSTED_PROXY_HOPS=1`을 넣는다. 넣지 않으면 모든 사용자가 Cloud Run 앞단 주소 하나로 보여 로그인 전 주소 한도(1분 30번)를 모두가 함께 쓴다. uvicorn의 `--forwarded-allow-ips='*'`는 쓰지 않는다(맨 왼쪽 주소를 위조할 수 있다).
- 접속 기록: 서버 프로그램 기록에서는 웹 명함 주소 값을 가린다. Cloud Run 요청 기록에서도 `/c/` 주소를 빼거나 열람 권한을 좁힌다.

## 첫 배포(비공개 테스트 직전)에서 잴 것

- 서울 리전 월 총액(DB 인스턴스, 저장 공간, 백업, 네트워크, 서버, 구조 변경 작업, 녹음 저장소, 녹음 변환을 맡는 작업)
- 한국에서 잰 응답 시간. 서버가 잠든 뒤의 첫 요청과 반복 요청을 나눠 잰다.
- 동시 요청 때 DB 연결 수. 지금 연결 풀은 서버 프로세스마다 최대 10개다.
- 백업에서 복원하는 데 걸린 시간
- 로그인, 쓰기, 읽기, 녹음 업로드가 실제로 되는지

## 감수하는 단점

- 요청이 없으면 서버가 0대로 줄어 첫 요청이 늦다. 사용자가 늘면 1대를 늘 켜 두는 설정을 검토한다.
- 가장 작은 공유형 DB는 Cloud SQL 가용성 보장(SLA)에서 빠진다. 초기에는 감수한다.
- 구글 클라우드에 묶인다. 서버는 일반 컨테이너이고 DB는 표준 PostgreSQL이라 옮길 수는 있다.

## 정해야 할 것

1. **Cloud Run + Cloud SQL, 서울 (추천)**: 서울에서 PostgreSQL 18 관리형을 쓰는 조합 중 견적을 확인한 곳에서 가장 싸다(월 약 12.2달러).
2. Azure Container Apps + 유연한 서버, 한국 중부: 조건은 같고 월 약 23.2달러다.
3. Render, 싱가포르: 월 약 13.3달러로 설정이 가장 단순하지만 한국과 멀다.

## 다시 검토할 조건

- 첫 배포에서 잰 월 총액이나 응답 시간이 예상과 크게 다르면 2순위를 다시 본다.
- 첫 배포 시점에 가격이나 기능이 바뀌었으면 배포 전에 표 1을 다시 확인한다.
- 사용자가 늘어 DB를 키워야 할 때 가격을 다시 비교한다.
- 국내 클라우드가 PostgreSQL 18과 작은 DB 사양을 내놓거나, Fly.io가 18을 지원하면 다시 비교한다.
