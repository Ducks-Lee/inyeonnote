# 009. 회의 녹음을 글로 바꾸는 방식

- 상태: 제안. 녹음 기준(최대 3시간, 화자 구분 없음, 분 단위 한도, 변환 성공 즉시 삭제)은 2026-11-28에 정했고, 출시용 서비스는 실제 녹음 시험 뒤 정한다. 시험은 무료 구간으로만 한다(리턴제로, AssemblyAI 모의 녹음, Speechmatics, faster-whisper). 아래 "무료로만 하는 시험" 절을 본다
- 추천: 서버에서 외부 음성 인식 서비스를 부른다. 후보 24곳의 필수 조건을 공식 자료로 확인한 뒤, 네 곳(CLOVA Speech, 리턴제로, Azure 한국 중부, AssemblyAI)을 실제 회의 녹음으로 시험해서 고른다.

## 배경

회의 기록 기능은 녹음을 글로 바꾼 뒤(음성 인식) Claude API로 짧게 요약한다. Claude Messages API에는 녹음을 직접 보낼 수 없어서, 글로 바꾸는 단계가 따로 있어야 한다. 출처: [Messages API 명세](https://platform.claude.com/docs/en/api/messages/create)

- 한국어 회의 녹음이다.
- 요금은 운영자가 내고, 사용자별 무료 한도를 둔다.
- 녹음은 개인정보다. 서버에 오래 두지 않는다.

## 사용자가 정한 기준

1. 최대 녹음 길이는 3시간이다.
2. 화자 구분(누가 언제 말했는지 나누는 기능)은 필요 없다.
3. 화면이 꺼진 동안에도 녹음한다.
4. 무료 한도는 녹음 분량(분)으로 센다.
5. 녹음 파일은 글 변환에 성공하면 바로 지운다.

## 3시간 녹음의 형식과 크기

| 형식 | 3시간 크기 | 판단 |
|---|---|---|
| WAV(16kHz, 16비트, 모노) | 약 346MB | 압축하지 않아 너무 크다 |
| MP3 128kbps | 약 173MB | AAC 추천안보다 4배 크다 |
| **AAC 32kbps, 모노 16kHz(.m4a)** | **약 43MB(약 41.2MiB)** | **추천.** 안드로이드 기본 녹음 기능으로 만들 수 있고, 아래 후보 대부분이 받는다 |
| Opus 24kbps | 약 32MB | 더 작지만 받는 서비스를 하나씩 확인해야 한다 |

계산: 초당 바이트 수 × 10,800초. 파일 머리 정보와 포장 정보를 뺀 크기다. 압축 녹음이 인식 정확도를 얼마나 떨어뜨리는지는 공개 자료가 없어서 시험 때 WAV와 비교한다.

41.2MiB는 서버 요청 본문 한도(Cloud Run, HTTP/1 연결에서 32MiB, [결정 기록 010](010-server-hosting.md))를 넘는다. 그래서 앱은 녹음을 서버를 거치지 않고 저장소에 바로 올린다.

## 후보 비교

### 고르는 절차

실제 녹음 시험은 돈과 시간이 들어서, 먼저 공식 자료로 후보를 거른 뒤 4곳만 시험한다.

1. **전체 후보 목록**: 외부 서비스, 직접 실행(내 GPU 서버, 관리형 GPU), 기기 안 인식을 모두 적는다.
2. **필수 조건 확인**: 여섯 가지 조건마다 아래 네 가지 판정 중 하나를 적는다. "미충족"이 하나라도 있을 때만 뺀다.
   - 충족: 공식 자료로 확인했다.
   - 조건부 충족: 설정을 바꾸거나 나눠 보내는 등 조건을 지키면 된다. 그 조건을 함께 적는다.
   - 확인 필요: 공식 자료에서 찾지 못했다(문의가 필요하거나, 목록에서 못 찾은 경우). 실제 회의 녹음을 보내기 전에 확인한다.
   - 미충족: 공식 자료로 안 된다는 것을 확인했다.
3. **나머지 기준 비교**: 남은 후보를 비용, 처리 시간, 한국어 품질 근거, 데이터 보관·처리 지역, 구현 부담, 업체 안정성으로 비교한다.
4. **시험 대상 선정**: 아래 우선순위로 4곳을 고르고, 곳마다 확인할 질문과 대신 넣을 후보를 적는다.

확인 방법: 가격과 정책은 2026-11-28에 공식 페이지와 공식 가격 자료를 직접 열어 확인했다.

- AWS는 가격 목록 API에서 서울 리전 Transcribe 일괄 처리 단가(초당 0.0001달러)를 조회했다.
- Azure는 소매 가격 API에서 한국 중부 Speech 일괄 처리 단가(시간당 0.18달러)를 조회했다.
- 원화는 1달러 = 1,334.9원, 1유로 = 1,462.65원(2026-11-27 유럽중앙은행 기준)으로 환산했다.
- 금액은 모두 화자 구분을 끈 값이고, 원화 요금은 부가세 별도다.

### 필수 조건 확인

꼭 필요한 조건:
1. 한국어를 지원한다.
2. 3시간 파일을 처리한다. 나눠 보내야 하면 "조건부 충족"으로 보고, 아래 세 경우를 나눠 적는다.
   - 분할 필수: 파일 크기나 길이 한도 때문에 반드시 나눠야 한다.
   - 시간 초과 시 분할: 한 파일로 보낼 수는 있지만 처리 시간 한도를 넘으면 나눠야 한다.
   - 권장 길이 초과: 한 파일로 되지만 공식 문서가 더 짧은 길이를 권한다.
3. 우리 서버에서 API로 부를 수 있다.
4. 보낸 녹음을 학습(서비스 개선)에 쓰지 않거나, 쓰지 않게 끌 수 있다.
5. 개인 개발자도 가입하고 결제할 수 있다.
6. 변환이 끝난 뒤 그 서비스에 남은 녹음 원본을 바로 지울 수 있다(삭제 요청 기능이 있거나, 녹음을 우리 저장소에만 두는 방식).

| 후보 | ① 한국어 | ② 3시간 | ③ 서버 API | ④ 학습 사용 | ⑤ 개인 가입 | ⑥ 녹음 삭제 | 결과 |
|---|---|---|---|---|---|---|---|
| CLOVA Speech | 충족 | 충족(6시간, 2GB) | 충족 | 확인 필요 | 확인 필요 | 확인 필요 | 통과(확인 필요 3건) |
| 리턴제로 | 충족(기본 언어) | 충족(4시간, 2GB) | 충족 | 확인 필요 | 조건부: 회원가입과 키 발급 안내는 있음. 결제 방법은 확인 필요 | 확인 필요(3일 뒤 삭제 안내는 변환 결과에 관한 것) | 통과(확인 필요 3건) |
| KT 지니 Dictation | 충족 | 조건부: 비동기 장문 180분까지라 3시간과 여유가 없다 | 충족 | 확인 필요 | 확인 필요(지금 판매 페이지를 찾지 못함. 명세서는 2022-07판) | 확인 필요 | 통과(확인 필요 3건) |
| NHN Cloud 음성 인식 | 확인 필요(예시는 한국어, 언어 목록은 못 찾음) | 확인 필요(파일 주소 150MB까지, 길이는 못 찾음) | 충족(비동기) | 확인 필요 | 확인 필요 | 확인 필요 | 통과(확인 필요 5건) |
| 다글로 | 충족(한국어 서비스) | 확인 필요 | 확인 필요("API 문의" 방식) | 확인 필요 | 확인 필요(공개 요금 없음) | 확인 필요 | 통과(확인 필요 5건) |
| OpenAI `gpt-transcribe` | 확인 필요(공식 문서에서 한국어 명시를 못 찾음) | 조건부: 분할 필수(파일 25MB, AAC 3시간은 두 조각 이상) | 충족 | 충족(학습에 쓰지 않음) | 충족 | 충족(전사 요청을 보관하지 않음) | 통과(확인 필요 1건) |
| Google Speech-to-Text V2 (Chirp 3) | 충족. 한국어가 되는 리전은 확인 필요 | 조건부: 권장 길이 초과(8시간까지 되지만 1시간 이하 권장) | 충족 | 충족(데이터 기록은 따로 동의할 때만) | 충족 | 확인 필요 | 통과(확인 필요 2건) |
| Google Gemini 3.5 Transcribe | 확인 필요(한국어 명시를 못 찾음) | 충족(9.5시간) | 충족 | 조건부: 유료 등급은 쓰지 않음 | 충족 | 확인 필요 | 통과(확인 필요 2건) |
| AWS Transcribe | 충족 | 충족(8시간, 2GB) | 충족 | 조건부: 기본은 서비스 개선에 쓰고, AWS Organizations의 거부 정책으로 끈다 | 충족 | 조건부: 녹음은 우리 S3에 두고 직접 지운다. AWS가 개선용으로 따로 둔 사본은 거부 정책을 켜야 생기지 않는다 | 통과 |
| Azure AI Speech 일괄 처리 | 충족(ko-KR 일괄 처리 지원) | 충족(파일 1GB. 240분 한도는 화자 구분을 켤 때만) | 충족 | 확인 필요(데이터 처리 문서에 학습 언급 없음) | 충족 | 충족(녹음은 우리 저장소에 둔다. 결과도 우리 저장소에 두거나 삭제 API·자동 삭제 시간 지정) | 통과(확인 필요 1건) |
| Deepgram Nova-3 | 충족 | 조건부: 시간 초과 시 분할(처리가 10분을 넘으면 시간 초과) | 충족 | 조건부: 기본은 개선 프로그램에 쓰고, 끌 수 있다 | 충족 | 확인 필요(변환 결과를 저장하지 않는다는 안내만 있음) | 통과(확인 필요 1건) |
| AssemblyAI | 충족 | 충족(10시간, 2.2GB) | 충족 | 조건부: 유료 계정은 관리 화면에서 끈다. 유럽 서버를 쓰면 학습에 쓰지 않는다. 무료 계정(미국 서버)은 끌 수 없다 | 충족 | 충족(삭제 요청 시 원본, 중간 파일, 결과를 지운다. 목록 조회로 삭제 확인) | 통과 |
| ElevenLabs Scribe v3 | 충족 | 충족(15시간, 5GB) | 충족 | 조건부: 누구나 설정에서 끌 수 있고, 끈 뒤 새로 보낸 데이터부터 적용 | 충족 | 확인 필요(변환 결과 삭제 API는 있음. 녹음 원본 삭제는 못 찾음. 바로 지우는 방식은 기업 고객 전용) | 통과(확인 필요 1건) |
| Speechmatics | 충족 | 확인 필요(요청 1GB 미만, 길이 한도는 못 찾음) | 충족 | 충족(할인 프로그램에 직접 가입할 때만 씀) | 충족 | 충족(API로 바로 삭제, 7일 뒤 자동 삭제) | 통과(확인 필요 1건) |
| Rev.ai | 확인 필요(기본 모델은 영어 전용. 언어 목록 페이지에서 한국어를 못 찾음) | 충족(17시간, 2GB) | 충족 | 확인 필요 | 충족 | 확인 필요 | 통과(확인 필요 3건) |
| Gladia | 조건부: Solaria-1 모델만 됨 | 조건부: 분할 필수(한 번에 135분, 1000MB) | 충족 | 조건부: 직접 가입하는 요금제는 기본으로 쓰지만 끌 수 있다 | 충족 | 충족(삭제 API) | 통과 |
| Mistral Voxtral 3 | 충족(파일 전사 언어 목록) | 확인 필요(음성과 단서 문장이 한 요청에 6만 5,536 토큰까지) | 충족 | 확인 필요 | 확인 필요 | 확인 필요 | 통과(확인 필요 4건) |
| Groq의 Whisper | 확인 필요(다국어라고만 적음) | 확인 필요(유료 등급 100MB, 길이·처리 한도는 못 찾음) | 충족 | 확인 필요 | 확인 필요 | 확인 필요 | 통과(확인 필요 5건) |
| Whisper·faster-whisper를 내 GPU 서버에서 실행 | 충족(Whisper 언어 목록) | 충족 | 충족(직접 만든 API) | 충족(녹음이 내 장비 밖으로 나가지 않음) | 해당 없음 | 충족 | 통과 |
| 관리형 GPU에서 실행(Modal 등) | 충족 | 충족 | 충족(직접 만든 API) | 확인 필요(내 코드로 처리하지만 업체 장비를 거침) | 충족 | 확인 필요(업체 쪽 임시 저장) | 통과(확인 필요 2건) |
| Replicate의 공개 Whisper 모델 | 충족 | 확인 필요(한 번 실행의 시간 한도) | 충족 | 확인 필요 | 충족 | 확인 필요 | 통과(확인 필요 3건) |
| 안드로이드 SpeechRecognizer | 기기에 따라 다름 | 확인 필요 | **미충족**: 우리 서버에서 부를 API가 없다 | 해당 없음 | 해당 없음 | 해당 없음 | **탈락**: ③ |
| ML Kit 음성 인식 | 충족(고급 모드 ko-KR, 기본 모드 ko-KR 베타) | 확인 필요 | **미충족**: 폰 안에서만 동작 | 해당 없음 | 해당 없음 | 해당 없음 | **탈락**: ③. 고급 모드는 픽셀 10·11과 일부 칩에서만 된다 |
| 기기 안 Whisper(whisper.cpp 등) | 충족 | 확인 필요(폰에서 3시간 처리 시간과 배터리) | **미충족**: 폰 안에서만 동작 | 해당 없음 | 해당 없음 | 해당 없음 | **탈락**: ③ |

기기 안 인식 세 가지는 녹음을 폰 밖으로 보내지 않을 수 있는 장점이 있지만(안드로이드 SpeechRecognizer는 기기에 따라 원격 서버로 보낼 수도 있다), 이번 설계(서버가 변환과 요약을 맡는 구조)의 필수 조건 ③을 채우지 못해 뺐다.

처음 판정에서 "확인하지 못함"을 이유로 뺐던 다글로, ElevenLabs, Rev.ai는 같은 기준을 적용해 다시 넣었다. ElevenLabs는 학습 사용을 누구나 끌 수 있다는 공식 안내를 확인했다.

### 나머지 기준 비교 (필수 조건을 통과한 후보)

| 후보 | 3시간 비용 | 처리 시간 | 한국어 품질 근거 | 보관 기간과 처리 지역 | 구현 부담 | 업체 |
|---|---|---|---|---|---|---|
| **CLOVA Speech** | 3,600원. 15초에 5원(공식 요금 예시로 계산) | 공식 수치 없음 | 공개 수치 없음 | ① 국내<br>② 보관 기간 확인 필요 | 중간. 비동기 결과를 완료 알림 주소나 네이버 클라우드 Object Storage로 받는다 | 네이버 클라우드 |
| **리턴제로** | 3,000원. 시간당 1,000원 | 붐비면 작업 시작이 30분 넘게 늦어질 수 있다고 밝힘 | 공개 수치 없음 | ① 국내 업체(처리 서버 위치 확인 필요)<br>② 변환 결과 3일 보관 후 삭제. 녹음 원본은 확인 필요 | 낮음. 파일을 직접 올리고 상태를 조회 | 국내 음성 인식 전문 업체 |
| KT 지니 Dictation | 확인 필요 | 공식 수치 없음 | 공개 수치 없음 | ① 국내<br>② 확인 필요 | 낮음. 파일을 올리고 작업 번호로 결과 조회 | 국내 통신사 |
| NHN Cloud 음성 인식 | 확인 필요 | 공식 수치 없음 | 공개 수치 없음 | ① 국내<br>② 확인 필요 | 낮음. 파일 주소를 넘기고 상태 조회 | 국내 클라우드 |
| **Azure 일괄 처리(한국 중부)** | 0.54달러(약 721원). 시간당 0.18달러 | 공식 수치 없음 | 공개 수치 없음 | ① 한국 중부<br>② 녹음은 우리 저장소. 결과는 우리 저장소 또는 Azure(삭제 API, 자동 삭제 시간 지정) | 중간. 녹음을 Azure가 읽을 수 있는 주소(공개 주소나 Azure 저장소의 임시 열람 주소)로 넘긴다 | 대형 클라우드 |
| AWS Transcribe(서울) | 1.08달러(약 1,442원). 초당 0.0001달러 | 공식 수치 없음 | 공개 수치 없음 | ① 서울 리전<br>② 녹음과 결과는 우리 S3. 작업 기록은 삭제 API | 중간. 서울 S3에 올리고 작업 상태 확인. 학습 거부 정책을 한 번 설정 | 대형 클라우드 |
| **AssemblyAI** | ① Universal-2: 0.45달러(약 601원)<br>② STT-3.7: 0.63달러(약 841원) | 공식 수치 없음 | 공개 수치 없음 | ① 미국 또는 유럽(선택)<br>② 삭제 요청 전까지 녹음은 24–48시간 뒤, 결과는 30일 뒤 삭제가 시작된다. 보관 시간을 1시간까지 줄일 수 있다 | 낮음. 파일을 직접 올리고 완료 알림 | 음성 인식 전문 업체 |
| ElevenLabs Scribe v3 | 0.60달러(약 801원). 시간당 0.20달러 | 공식 수치 없음 | 업체가 한국어를 "좋음"(단어 오류율 10–20%) 등급으로 공개 | ① 해외<br>② 기본으로 보관. 결과 삭제 API 있음 | 낮음 | 음성 생성·인식 업체 |
| Speechmatics | ① Melia 1: 0.36달러(약 481원)<br>② Enhanced: 1.14달러(약 1,522원). 한국어에 어느 모델이 맞는지 확인 필요 | 공식 수치 없음 | 공개 수치 없음 | ① 해외<br>② 일괄 처리 녹음·결과 7일 뒤 자동 삭제, API로 바로 삭제 가능 | 낮음. 작업 제출 후 완료 알림 | 음성 인식 전문 업체 |
| Gladia | Solaria-1: 0.81유로(약 1,185원). 시간당 0.27유로 | 공식 수치 없음 | 공개 수치 없음 | ① 해외<br>② 유료 계정 녹음 3주 보관, 삭제 API 있음 | 높음. 분할 필수(135분 한도라 두 조각) | 음성 인식 전문 업체 |
| Deepgram Nova-3 | 0.77달러(약 1,033원). 분당 0.0043달러 | 처리 10분 넘으면 시간 초과 | 공개 수치 없음 | ① 해외<br>② 변환 결과를 저장하지 않는다고 밝힘 | 높음. 3시간 파일이 10분 안에 처리되지 않으면 나눠야 한다 | 음성 인식 전문 업체 |
| OpenAI `gpt-transcribe` | 0.81달러(약 1,081원). 분당 0.0045달러 | 공식 수치 없음 | 공개 수치 없음 | ① 해외<br>② 전사 요청은 보관하지 않음 | 높음. 25MB씩 나누고 이어 붙여야 함. 이전 모델은 2027-02-26 종료가 공지됨 | 대형 AI 업체 |
| Google Chirp 3 | ① 표준 2.88달러(약 3,845원)<br>② 할인 일괄 0.54달러(약 721원) | 할인 일괄은 24시간 안에 처리 | 공개 수치 없음 | ① 리전 선택(한국어가 되는 리전 확인 필요)<br>② 보관 확인 필요 | 중간. Cloud Storage 주소로 일괄 처리. 1시간 이하 권장 | 대형 클라우드 |
| Gemini 3.5 Transcribe | 오디오 입력만 0.54달러(약 721원). 출력 요금 별도 | 공식 수치 없음 | 한국어 명시를 찾지 못함 | 해외. 유료 등급은 학습에 쓰지 않음 | 중간. 파일 업로드 후 호출 | 대형 클라우드 |
| Mistral Voxtral 3 | 확인 필요 | 공식 수치 없음 | 공개 수치 없음 | ① 해외<br>② 확인 필요 | 확인 필요(한 요청의 길이 한도) | AI 모델 업체 |
| Groq의 Whisper | ① large-v3: 시간당 0.111달러, 3시간 약 445원<br>② large-v3-turbo: 3시간 약 160원 | 공식 수치 없음 | Whisper 공식 저장소의 언어별 오류율 | ① 해외<br>② 확인 필요 | 중간. 파일 주소를 넘긴다 | AI 추론 업체 |
| 다글로, Rev.ai | 확인 필요(다글로는 문의, Rev.ai는 한국어 확인 필요) | 공식 수치 없음 | 공개 수치 없음 | 확인 필요 | 확인 필요 | ① 국내 업체<br>② 해외 업체 |
| 내 GPU 서버에서 faster-whisper | 외부 API 사용료 없음. GPU 서버를 늘 켜 두는 비용 | 공식 저장소 예시: GPU(RTX 3070 Ti)에서 13분 녹음을 16–17초(묶음 처리). 같은 장비·모델·설정으로 단순 환산하면 3시간에 약 4분 | Whisper 공식 저장소에 언어별 오류율 그림(Common Voice 15, Fleurs) | 녹음이 내 장비 밖으로 나가지 않음 | 매우 높음. GPU 서버, 드라이버, 모델 갱신을 직접 관리 | 오픈소스 |
| Modal에서 faster-whisper | GPU 초당 요금(L4 0.000222달러, T4 0.000164달러). 예: L4로 10분 걸리면 약 0.13달러 | 시험 필요 | 위와 같음 | 업체 데이터센터(위치 확인 필요) | 높음. 실행 코드와 배포를 직접 만든다 | 관리형 GPU 업체 |
| Replicate 공개 Whisper | T4 초당 0.000225달러. 3시간 실행 시간은 확인 필요 | 시험 필요 | 위와 같음 | 업체 데이터센터(확인 필요) | 중간. 공개 모델 호출 | 관리형 GPU 업체 |

같은 조건으로 한국어 품질을 비교한 공개 자료는 찾지 못했다. 그래서 품질은 실제 녹음 시험으로 정한다.

서비스가 운영자에게 주는 무료 구간(앱 사용자 무료 한도와는 별개다):
- 매달 다시 생김: CLOVA 20분(Free 플랜), AWS 60분(첫 변환 요청부터 12개월), Modal 30달러
- 한 번만 줌: 리턴제로 600분(계정의 첫 앱에 한 번, 초기화되지 않음), AssemblyAI 무료 계정(파일 변환 185시간까지), Speechmatics 100달러, Gladia 50유로, Deepgram 200달러
- Azure 무료 등급은 일괄 처리를 지원하지 않는다.

### 시험 대상과 이유

고르는 우선순위:
1. 3시간 녹음을 한 파일로 보낼 수 있다. "분할 필수"와 "시간 초과 시 분할"은 뒤로 미룬다. 나누면 조각 경계에서 말이 잘리고 실패 처리가 복잡해진다.
2. 학습 끄기(④)와 녹음 삭제(⑥)가 공식 자료로 충족이거나, 연동 시험에서 바로 확인할 수 있다.
3. 국내에서 처리하는 곳을 먼저 본다. 해외로 보내면 국외 이전 고지가 추가로 필요하다.
4. 같은 조건이면 싼 곳을 고른다.
5. 네 자리는 서로 다른 질문에 답하도록 나눈다.

| 자리 | 시험 대상 | 이 자리에서 확인할 질문 | 고른 이유 | 대신 넣을 후보 |
|---|---|---|---|---|
| 1. 국내 한국어 전문 | **CLOVA Speech** | 국내 전문 서비스가 3시간 3,600원을 낼 만큼 정확한가 | 국내 처리, 6시간까지 한 파일 | KT 지니 Dictation |
| 2. 국내 업체 두 번째 | **리턴제로** | 국내 업체 중 더 싼 곳도 비슷한가. 붐빌 때 얼마나 늦는가 | 4시간까지 한 파일, 3시간 3,000원. 무료 600분으로 시험 비용이 0원이다. 처리 서버 위치는 확인 필요 | KT, NHN Cloud |
| 3. 국내 리전 대형 클라우드 | **Azure 한국 중부** | 국내 리전의 대형 클라우드가 국내 전문 서비스만큼 되는가 | 한국 중부에서 ko-KR 일괄 처리를 공식 문서로 확인했다. 3시간 약 721원으로 AWS 서울의 절반이고, 녹음을 우리 저장소에만 둔다. 학습 사용 여부는 확인 필요 | AWS Transcribe 서울 |
| 4. 해외 저가 | **AssemblyAI** | 해외로 보낼 만큼 싸고 정확한가 | 10시간까지 한 파일, 3시간 약 601원. 삭제 요청으로 원본까지 지운다. 유럽 서버를 쓰면 학습에 쓰지 않는다(유럽 서버의 한국어 지원과 요금은 확인 필요) | Speechmatics, ElevenLabs |

넣지 않은 후보:
- AWS Transcribe 서울: 조건은 모두 확인했지만 Azure 한국 중부보다 두 배 비싸고, 학습 거부 정책을 따로 설정해야 한다. 3번 자리의 첫 대체 후보다.
- KT 지니 Dictation: 국내 처리이고 비동기 장문 API가 있다. 하지만 한도가 180분이라 3시간 녹음과 여유가 없고, 지금 판매 페이지와 요금, 개인 가입 조건을 찾지 못했다. 이 세 가지가 확인되면 1·2번 자리의 대체 후보다.
- NHN Cloud 음성 인식, 다글로, Mistral, Groq, Rev.ai: 확인 필요 칸이 많다. 특히 Groq는 3시간 약 445원으로 싸서, 길이 한도와 데이터 정책이 확인되면 4번 자리 후보로 본다.
- Speechmatics: 값(Melia 1 약 481원)과 삭제 기능이 좋지만, 길이 한도와 한국어에 맞는 모델을 확인하지 못했다. 4번 자리의 첫 대체 후보다.
- ElevenLabs: 한국어 품질 등급을 공개한 유일한 곳이지만, 녹음 원본을 바로 지우는 방법을 찾지 못했다.
- OpenAI, Gladia: 분할 필수. Deepgram: 시간 초과 시 분할. Google Chirp 3: 권장 길이 초과이고, 한국어가 되는 리전을 확인하지 못했다.
- Gemini: 한국어 지원 명시를 찾지 못했다.
- 직접 실행: 내 GPU 서버는 녹음이 내 장비 밖으로 나가지 않는 장점이 있지만 운영 부담이 가장 크다.
  - Modal과 Replicate는 업체 장비를 거친다.
  - 내 PC에 쓸 만한 GPU가 있으면 외부 API 사용료 없이 faster-whisper를 다섯 번째 비교군으로 돌려 본다.
  - 외부 서비스 비용이 커지면 다시 본다.

화자 구분이 필요 없어지면서 화자 구분 요금과 "조각마다 화자 번호가 달라지는" 문제는 고려하지 않는다.

출처:

- CLOVA: [CLOVA 요금](https://www.ncloud.com/product/aiService/clovaSpeech), [CLOVA 제한](https://guide.ncloud-docs.com/docs/clovaspeech-spec), [CLOVA 비동기 결과 전달](https://api.ncloud-docs.com/docs/ai-application-service-clovaspeech-longsentence-local)
- 리턴제로: [리턴제로 요금](https://developers.rtzr.ai/docs/pricing/), [리턴제로 파일 인식](https://developers.rtzr.ai/docs/stt-file/), [리턴제로 보관](https://developers.rtzr.ai/docs/), [리턴제로 FAQ(무료 600분)](https://developers.rtzr.ai/docs/faq/)
- 다글로: [다글로 요금제](https://daglo.ai/pricing)
- AWS: [AWS 가격 목록 API(서울)](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/index.json), [AWS 한도](https://docs.aws.amazon.com/general/latest/gr/transcribe.html), [AWS 언어](https://docs.aws.amazon.com/transcribe/latest/dg/supported-languages.html), [AWS 학습 거부](https://docs.aws.amazon.com/transcribe/latest/dg/opt-out.html), [AWS 입력과 출력](https://docs.aws.amazon.com/transcribe/latest/dg/how-input.html), [AWS 작업 삭제 API](https://docs.aws.amazon.com/transcribe/latest/APIReference/API_DeleteTranscriptionJob.html), [AWS 무료 구간](https://aws.amazon.com/transcribe/pricing/)
- Azure: [Azure 소매 가격 API(한국 중부)](https://prices.azure.com/api/retail/prices), [Azure 음성 한도](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-services-quotas-and-limits), [Azure 빠른 전사](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/fast-transcription-create), [Azure 데이터 처리](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/speech-service/speech-to-text/data-privacy-security), [Azure 언어](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support?tabs=stt), [Azure 리전별 기능](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/regions), [Azure 일괄 처리 입력](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/batch-transcription-audio-data)
- AssemblyAI: [AssemblyAI 가격](https://www.assemblyai.com/pricing), [AssemblyAI 언어](https://www.assemblyai.com/docs/pre-recorded-audio/supported-languages), [AssemblyAI 보관과 학습](https://www.assemblyai.com/docs/data-retention-and-model-training.md), [AssemblyAI 학습 거부](https://assemblyai.com/docs/faq/how-to-opt-out-of-data-sharing-for-our-model-improvement-program.md), [AssemblyAI 처리 지역](https://assemblyai.com/docs/pre-recorded-audio/select-the-region.md), [AssemblyAI 무료 계정](https://www.assemblyai.com/pricing), [AssemblyAI 삭제 API](https://assemblyai.com/docs/pre-recorded-audio/delete-transcripts.md)
- ElevenLabs: [ElevenLabs 가격](https://elevenlabs.io/pricing/api), [ElevenLabs 음성 인식](https://elevenlabs.io/docs/capabilities/speech-to-text), [ElevenLabs 무보관 모드](https://elevenlabs.io/docs/developers/resources/zero-retention-mode), [ElevenLabs 학습 설정](https://elevenlabs.io/docs/help-center/legal/is-my-data-used-to-improve-eleven-labs-ai-models), [ElevenLabs 결과 삭제 API](https://elevenlabs.io/docs/api-reference/speech-to-text/delete)
- Speechmatics: [Speechmatics 가격](https://www.speechmatics.com/pricing), [Speechmatics 언어](https://docs.speechmatics.com/speech-to-text/languages), [Speechmatics 한도](https://docs.speechmatics.com/speech-to-text/batch/limits)
- Rev.ai: [Rev.ai 가격](https://www.rev.ai/pricing), [Rev.ai 언어](https://www.rev.ai/languages), [Rev.ai 모델](https://docs.rev.ai/api/asynchronous/transcribers.md), [Rev.ai 보관](https://docs.rev.ai/api/security.md)
- Gladia: [Gladia 가격](https://www.gladia.io/pricing), [Gladia 언어](https://docs.gladia.io/chapters/language/supported-languages), [Gladia 파일 한도](https://docs.gladia.io/chapters/limits-and-specifications/supported-formats.md), [Gladia 보관](https://docs.gladia.io/chapters/limits-and-specifications/data-retention.md)
- Deepgram: [Deepgram 가격](https://deepgram.com/pricing), [Deepgram 파일 인식](https://developers.deepgram.com/docs/pre-recorded-audio), [Deepgram 언어](https://developers.deepgram.com/docs/models-languages-overview), [Deepgram 개선 프로그램](https://developers.deepgram.com/docs/the-deepgram-model-improvement-partnership-program)
- OpenAI: [OpenAI 가격](https://developers.openai.com/api/docs/pricing), [OpenAI 파일 전사](https://developers.openai.com/api/docs/guides/speech-to-text), [OpenAI 종료 일정](https://developers.openai.com/api/docs/deprecations), [OpenAI 데이터 정책](https://developers.openai.com/api/docs/guides/your-data)
- Google: [Google 가격](https://cloud.google.com/speech-to-text/pricing), [Google 한도](https://docs.cloud.google.com/speech-to-text/v2/quotas), [Google Chirp 3](https://docs.cloud.google.com/speech-to-text/v2/docs/chirp_3-model), [Google 언어·리전](https://docs.cloud.google.com/speech-to-text/docs/speech-to-text-supported-languages), [Google 데이터 기록 약관](https://cloud.google.com/speech-to-text/docs/data-logging-terms), [Gemini 오디오](https://aistudio.google.com/docs/audio), [Gemini 가격](https://aistudio.google.com/docs/pricing), [Google 할인 일괄 처리](https://docs.cloud.google.com/speech-to-text/docs/reference/rpc/google.cloud.speech.v2), [Google Chirp 3 모델](https://docs.cloud.google.com/speech-to-text/docs/models/chirp-3)
- Whisper: [Whisper 저장소](https://github.com/openai/whisper), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [whisper.cpp](https://github.com/ggml-org/whisper.cpp)
- Modal: [Modal 가격](https://modal.com/pricing)
- Replicate: [Replicate Whisper](https://replicate.com/openai/whisper), [Replicate 가격](https://replicate.com/pricing)
- 기기 안 인식: [안드로이드 SpeechRecognizer](https://developer.android.com/reference/android/speech/SpeechRecognizer), [ML Kit 음성 인식](https://developers.google.com/ml-kit/genai/speech-recognition/android)
- KT: [KT AI API 명세서](https://cloud.kt.com/download/KT_AI_API_standard_v1.1.pdf)
- NHN: [NHN Cloud 음성 인식 API](https://docs.nhncloud.com/ko/AI%20Service/Speech%20to%20Text/ko/api-guide-v2.1/)
- Mistral: [Mistral 언어](https://docs.mistral.ai/studio/audio/specs-and-limits/languages), [Mistral 한도](https://docs.mistral.ai/studio/audio/specs-and-limits/limits)
- Groq: [Groq 음성 인식](https://console.groq.com/docs/speech-to-text)


## 결정과 이유

서버에서 외부 음성 인식 서비스를 부른다. 앱은 녹음 파일만 올리고, API 키는 서버에만 둔다. 서비스는 위 시험 대상 네 곳을 시험해서 고른다.

- 기기 안 인식은 서버가 변환과 요약을 맡는 구조와 맞지 않고, 고급 모드는 일부 기기에서만 된다.
- 직접 실행은 녹음을 밖으로 보내지 않을 수 있지만, 1인 운영에 GPU 서버 관리 부담이 크다.
- 1시간 기준일 때의 시험 후보(CLOVA, OpenAI, Google Chirp 3, Deepgram)는 3시간 기준에서 세 곳이 나눠 보내야 하거나 그럴 가능성이 있어 바뀌었다.

## 처리 흐름

3시간 녹음은 한 번의 요청으로 기다릴 수 없다. 또 Cloud Run은 응답을 보낸 뒤 같은 서버 프로세스가 계속 일한다고 기대할 수 없으므로, 기다리는 일은 서버가 따로 실행하는 작업(Cloud Run 작업 등)에 맡긴다. 작업 하나하나의 상태(업로드 대기, 업로드 완료, 변환 중, 변환 완료, 녹음 삭제 완료, 실패)는 DB에 남기고, 각 단계는 그 상태를 보고 움직인다.

1. **분량 예약**: 앱이 녹음 길이를 서버에 알리면, 서버는 로그인과 남은 무료 분량을 확인하고 그 분량을 미리 잡아 둔다. 그다음 녹음 파일 하나에만 쓸 수 있는 이어 올리기 주소(끊겨도 이어서 올릴 수 있는 업로드 주소)와 작업 번호를 준다.
2. **업로드**: 앱이 녹음을 저장소(서울 Cloud Storage)에 바로 올린다. 네트워크가 끊기면 같은 주소로 이어서 올린다. 폰의 녹음 원본은 서버가 업로드 완료를 확인할 때까지 지우지 않는다.
3. **업로드 확인**: 서버는 앱의 "다 올렸다"는 말이 아니라 저장소에 파일이 다 올라왔는지를 직접 보고 판단한다. 그래서 주소 만료 직전에 업로드가 끝난 경우도 같은 규칙으로 처리된다. 그다음 실제 길이(3시간 이하)와 크기를 확인한다.
   - 실제 길이가 예약한 분량보다 길면, 남은 무료 분량에서 차이만큼 더 잡는다. 모자라면 변환하지 않고 파일을 지운 뒤 앱에 알린다.
   - 정해진 시간 안에 업로드가 끝나지 않으면 잡아 둔 분량을 돌려주고, 올라온 조각을 지운다.
4. **변환 맡기기**: 상태가 "업로드 완료"인 작업만 음성 인식 서비스에 맡기고, 서비스가 준 작업 번호를 저장한 뒤 상태를 "변환 중"으로 바꾼다. 결과는 서비스의 완료 알림이나 정해진 간격의 상태 조회로 받는다.
5. **결과 저장과 차감**: 변환 결과를 DB에 저장하면서 상태를 "변환 완료"로 바꾸고, 예약한 분량을 실제 사용으로 확정한다. 이 두 가지는 한 번에 처리한다. 같은 완료 알림이 두 번 오거나 작업이 다시 실행돼도, 이미 "변환 완료"인 작업은 건너뛰므로 변환과 차감이 두 번 일어나지 않는다.
6. **녹음 삭제**: 결과 저장 직후 저장소의 녹음과 음성 인식 서비스 쪽 녹음을 지우고, 둘 다 지워지면 상태를 "녹음 삭제 완료"로 바꾼다. 결과 저장 직후 서버가 멈춰도, 주기적으로 도는 정리 작업이 "변환 완료인데 녹음이 남은" 작업을 찾아 다시 지운다.
7. **요약**: 저장된 글만 가지고 따로 한다. 실패하면 요약만 다시 시도한다.
8. 앱은 작업 번호로 진행 상태를 확인한다.

이 작업을 돌리는 비용은 [결정 기록 010](010-server-hosting.md)의 월 견적에 들어 있지 않아, 비공개 테스트 직전 첫 배포 때 잰다. 서울 저장소로 바로 올리기와 삭제도 그때 실제 환경에서 시험한다.

### 녹음 삭제 범위

"변환 성공 즉시 삭제"는 다음을 모두 지우는 것으로 정한다. 실패·취소·계정 삭제 때도 같다.

- 폰에 남은 녹음 원본(서버가 업로드 완료를 확인한 뒤)
- 서버 저장소의 녹음. Cloud Storage의 "지운 파일 보관"(기본 7일)은 0일로 꺼서 삭제 약속과 맞춘다.
- 음성 인식 서비스에 올라간 원본과 처리 중간 파일. 서비스마다 삭제 방법과 지워졌는지 확인하는 방법이 다르다.
    - 실제 회의 녹음을 보내기 전에 시험 대상 네 곳의 삭제 방법을 확인해 이 절에 적는다.
    - 이때 "삭제를 요청한 시각"과 "실제로 지워진 시각"을 나눠 적는다.
    - 예를 들어 AssemblyAI는 삭제 요청을 받으면 지운다고 밝히지만, 보관 시간을 지정해 자동으로 지울 때는 업체가 쓰는 저장소의 처리 시간 때문에 몇 시간에서 며칠 늦어질 수 있다고 적었다.
- 녹음을 학습에 쓰지 않게 하는 설정, 녹음 원본 삭제, 중간 파일 삭제, 변환 결과 보관은 서로 다른 항목이다. 하나가 된다고 나머지가 되는 것이 아니므로 하나씩 확인한다.

국외 이전 검토에는 해외 음성 인식 서비스뿐 아니라 Claude로 보내는 회의 원고도 넣는다.

## 화면이 꺼진 동안의 녹음 (앱)

- 녹음은 마이크용 포그라운드 서비스(화면이 꺼져도 알림을 띄운 채 계속 도는 작업)로 한다. 필요한 권한은 `RECORD_AUDIO`(실행 중 허락), `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MICROPHONE`이고 서비스 종류는 `microphone`이다. 지금 앱에는 마이크 권한이 없다.
- 안드로이드 14 이상을 대상으로 하면 마이크 포그라운드 서비스는 앱이 화면에 보이는 동안 시작해야 한다. 앱이 뒤에 있을 때는 시작할 수 없다. 그래서 "녹음 시작" 버튼을 누르는 순간 서비스를 시작한다.
- 안드로이드 13 이상은 알림 권한(`POST_NOTIFICATIONS`)을 따로 묻는다. 거절해도 녹음은 되지만 알림이 알림창에 보이지 않고 작업 관리자에만 보인다. 녹음 중임을 알 수 있게 권한을 요청한다.
- 3시간이 되면 녹음을 자동으로 멈춘다.
- 시험 폰에서 확인할 것: ① 화면을 끈 채 3시간 녹음 ② 통화가 와서 마이크가 끊길 때 ③ 네트워크가 끊겼다 돌아올 때 업로드 이어 올리기 ④ 제조사의 배터리 절약 기능이 녹음을 멈추는지

출처: [포그라운드 서비스 종류](https://developer.android.com/develop/background-work/services/fgs/service-types), [백그라운드 시작 제한](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start), [알림 권한](https://developer.android.com/develop/ui/views/notifications/notification-permission), [Cloud Storage 이어 올리기](https://docs.cloud.google.com/storage/docs/performing-resumable-uploads)

## 무료 한도

- 녹음 분량(분)으로 센다. 시험 대상 네 곳의 기본 변환료로 보면 3시간 녹음 한 번에 약 601원(AssemblyAI)에서 3,600원(CLOVA)이 든다. 분당으로는 CLOVA 20원, 리턴제로 약 17원, Azure 한국 중부 약 4원, AssemblyAI(Universal-2) 약 3.3원이다.
- 요약 비용은 따로 센다. 둘 다 운영 전체 하루 예산에 넣고, 호출 전에 예상 비용을 예약해 재시도 때 두 번 차감하지 않게 한다.
- 한도 수치는 시험에서 나온 비용을 보고 정한다.

## 코드 구조

회의 기록 모듈에 "녹음을 글로 바꾸는 기능" 인터페이스를 두고, 서비스별 연결 코드는 외부 서비스에 연결하는 코드를 모아 두는 곳(인프라 계층)에 둔다. 인터페이스에는 작업 번호, 진행 상태, 시간 구간, 실패 종류를 담는다. 서비스마다 업로드 방식(파일 직접 전송, 저장소 주소 전달)과 재시도가 달라서 서비스마다 따로 검증한다.

## 실제 녹음 시험 계획

시험은 내 PC에서 띄운 서버가 외부 음성 인식 서비스를 부르는 방식으로 한다. 앱 서버와 DB를 클라우드에 올리지 않고 할 수 있다. 다만 서비스마다 외부 계정이 필요하고, 일부는 임시 저장소가 필요하다.
- CLOVA: 비동기 결과를 받으려면 완료 알림을 받을 공개 주소나 네이버 클라우드 Object Storage가 필요하다.
- Azure: 녹음을 Azure가 읽을 수 있는 주소로 넘겨야 한다. Azure 저장소에 잠시 올리고 임시 열람 주소를 쓴다.
- 리턴제로와 AssemblyAI: 파일을 직접 올린다.

시험 순서:

1. **녹음 준비**: 실제 회의 녹음 3개(5분, 30분, 3시간). 3시간 녹음은 실제 긴 회의 하나로 하고, 짧은 녹음을 이어 붙이지 않는다(이어 붙이면 소음과 말투가 실제와 달라진다). 세 명 이상이 말하고, 겹쳐 말하기, 소음, 사람 이름, 숫자가 들어가게 한다. 녹음에 나오는 사람에게 동의를 받는다.
2. **먼저 모의 녹음으로 연동 시험**: 민감한 내용이 없는 3시간 녹음을 네 곳에 한 번씩 보낸다.
    - 이때 ① 3시간 파일이 나누지 않고 처리되는지 ② 필수 조건 표의 "확인 필요" 칸(학습 사용 끄기, 개인 가입, 녹음 삭제 방법)을 확인한다.
    - 확인이 안 되는 곳은 실제 녹음을 보내지 않고 대신 넣을 후보로 바꾼다.
    - AssemblyAI는 유럽 서버를 쓰거나 유료 계정으로 바꿔 학습 사용을 끈 뒤에만 실제 녹음을 보낸다.
3. **형식 비교**: 5분 녹음을 WAV로 한 번 더 보내, AAC 32kbps와 정확도 차이를 본다.
4. **정답 만들기**:
    - 받아쓰기 정답: 5분 녹음은 전체를, 30분과 3시간은 초반·중간·후반에서 5분씩 사람이 받아 쓴다. 띄어쓰기와 문장부호를 셀지 미리 정한다.
    - 요약 정답표: 회의 전체의 결정 사항, 담당자, 기한을 따로 표로 만든다. 3시간 회의는 회의 참석자가 회의 직후 정리한 결정 목록을 쓴다. 일부 구간 원고로 만든 요약과 전체 녹음 요약을 비교하면, 원고에 없는 구간의 결정 사항이 오류로 잘못 세어지기 때문이다.
5. **변환 비교**: 같은 파일을 서비스마다 보내고 기록한다.
    - ① 글자 오류율: 받아쓰기 정답이 있는 같은 구간끼리만 비교한다.
    - ② 올리기부터 결과까지 걸린 시간. 3시간 파일은 붐비는 시간과 한가한 시간에 한 번씩 보낸다. 이 두 번의 결과는 그 파일의 비교에만 쓴다. 서비스의 일반적인 실패율이나 붐빌 때 지연을 추정하기에는 표본이 너무 적다.
    - ③ 실패와 재시도
    - ④ 실제 청구 금액
    - ⑤ 녹음 삭제 요청이 실제로 되는지(삭제 요청 시각과 조회에서 사라진 시각)
6. **요약 비교**: 같은 Claude 모델과 프롬프트로 각 변환 결과를 요약하고, 요약 정답표와 비교한다. 평가자는 서비스 이름을 가린 채 결정 사항, 담당자, 기한이 빠졌는지, 없던 것이 들어갔는지 센다.
7. **합격 기준**을 시험 전에 정한다. 정할 것: ① 글자 오류율 상한 ② 빠지거나 잘못 들어간 결정 항목 수 ③ 3시간 파일의 허용 대기 시간 ④ 삭제 성공 조건. 비용과 요약 품질을 함께 보고 고른다.
8. **예상 비용**: 서비스 한 곳에 모의 3시간 1회(180분), WAV 5분 1회(5분), 실제 녹음 3개(215분), 3시간 녹음 한 번 더(180분)를 보내 모두 580분이다.
    - 무료 구간을 빼고 계산하면 약 25,500원이다(CLOVA 11,600원, 리턴제로 9,667원, Azure 2,323원, AssemblyAI 1,936원).
    - 무료 구간을 쓰면 약 13,900원이다. 리턴제로는 무료 600분, AssemblyAI는 무료 계정 185시간 안에 들어가고, CLOVA 11,600원과 Azure 2,323원만 낸다.
    - 부가세, 재시도, Claude 요약 비용, 임시 저장소와 전송 요금은 뺐다(임시 저장소는 녹음 몇 GB를 며칠 두는 정도라 수십 원 수준으로 본다).
    - 시험은 돈이 들고 서비스마다 계정이 필요하므로 사용자 승인 뒤에 한다.

### 무료로만 하는 시험

시험 비용을 내지 않기로 했다. 돈을 내야 하는 CLOVA와 Azure는 빼고, 무료 구간이나 무료 크레딧으로 580분을 감당할 수 있는 곳만 시험한다.

| 자리 | 시험 대상 | 무료로 되는 이유 | 조건 |
|---|---|---|---|
| 1. 국내 업체 | 리턴제로 | 계정에 한 번 주는 무료 600분이 580분보다 많다 | 처리 서버 위치, 학습 사용, 녹음 삭제는 확인 필요 |
| 2. 해외 저가 | AssemblyAI | 무료 계정은 파일 변환 185시간까지 | 무료 계정은 학습 사용을 끌 수 없으므로 **모의 녹음만** 보낸다. 실제 회의 녹음은 보내지 않는다 |
| 3. 해외 전문 | Speechmatics | 처음 주는 100달러 크레딧. 580분은 Melia 1 기준 약 4.6달러다 | 길이 한도를 못 찾았으므로 모의 3시간 파일로 먼저 확인한다. 한국어에 맞는 모델도 확인한다 |
| 4. 내 PC | faster-whisper | 이 PC의 그래픽카드(RTX 4060 Ti 8GB)로 돌려 외부 사용료가 없다 | 녹음이 PC 밖으로 나가지 않으므로 실제 녹음도 쓸 수 있다 |

- 무료 크레딧을 받으려고 카드를 등록해야 하는지는 가입할 때 확인한다. 카드를 등록해야 하면 그 서비스는 빼고 알린다.
- 잃는 것: 국내 한국어 전문 서비스(CLOVA)와 국내 리전 대형 클라우드(Azure)의 정확도를 직접 재 보지 못한다. 무료 시험 결과가 모두 기준에 못 미치면 그때 CLOVA 한 곳만 유료로 시험할지 다시 정한다(약 11,600원).
- 실제 회의 녹음을 보내는 곳은 리턴제로, Speechmatics, faster-whisper뿐이다. 리턴제로는 학습 사용과 삭제가 확인되기 전까지 모의 녹음만 보낸다.

## 1차 구현: 이 PC의 로컬 모델 (2026-11-29)

외부 서비스 시험 전에 녹음부터 요약까지 전체 흐름을 먼저 만들었다. 글로 바꾸는 부분은 설정으로 갈아 끼울 수 있다.

- 코드는 회의 기록 모듈이 아니라 따로 둔 회의 녹음 모듈(`recordings/`)에 있다. 회의 기록 모듈은 회의 확인과 삭제 알림만 내준다.
- 글로 바꾸기: faster-whisper(large-v3-turbo, 한국어, 그래픽카드 사용)
- 요약: 개발 때 Ollama(EXAONE 3.5 7.8B), 운영 때 Claude Haiku 5.5. 요약 모델 이름은 설정이다.
- 로컬 요약 모델 EXAONE은 비상업 라이선스라 개발 시험용이다. 출시 전 Claude API 또는 상업 이용이 허락된 모델로 바꿔야 한다.
- 요약은 Claude Haiku 5.5로 정했다. 비용 추정: 한국어 1글자 약 1.447토큰(토큰 집계 API로 잼), 1시간 회의 약 5원.
- 요약 비용: 요약 호출마다 최대 비용(입력 1글자 1.5토큰, 출력은 최대 길이)을 운영 전체 하루 예산에서 잡고 그 값으로 정산한다. 요약 횟수는 녹음 한 건에 한 번으로 센다(기본 하루 20번, 한 달 200번).
- 처리 흐름은 위 "처리 흐름"보다 단순하다.
  - 앱이 서버로 바로 올리고, 서버 안의 작업 하나가 순서대로 처리한다.
  - 지금은 앱이 녹음 파일을 서버로 바로 보낸다(60MB 상한, 서버 디스크에 잠깐 저장). 운영 배포 전에 저장소(Cloud Storage)로 바로 올리는 방식으로 바꿔야 한다.
  - Cloud Run 요청 크기 상한 때문이다.

### 이 PC에서 잰 속도와 메모리

- PC: RTX 4060 Ti 8GB(8,188MB). 평소 화면에 약 1.9GB를 쓴다.
- 시험 녹음: 윈도 음성 합성으로 만든 영어 회의 대본(한국어 음성이 PC에 없어서). 언어는 한국어로 지정했다.

| 녹음 길이 | 글로 바꾸기 | 요약 | 그래픽카드 메모리 최대 |
|---|---|---|---|
| 84초(첫 실행, 모델 읽기 포함) | 11.3초 | 13.1초 | 7,509MB |
| 419초(첫 실행) | 19.2초 | 13.1초 | 7,740MB |
| 419초(모델이 이미 올라간 상태) | 15.1초 | 13.1초 | 7,740MB |

- 녹음 1분당 처리 시간(모델이 올라간 상태): 글로 바꾸기 약 2.2초, 요약까지 합쳐 약 4.0초
- 그래픽카드 메모리가 거의 찬다(8,188MB 중 7,740MB). Ollama가 요약 모델을 약 5.7GB로 올려 두기 때문이다.
- 한국어 회의 대본 1,055자를 EXAONE으로 요약하면 첫 실행 92.4초(모델 읽기), 그다음 3.1초였다.
- 아쉬운 점: 요약이 회의에서 말하지 않은 연도를 붙인 적이 있다. 프롬프트에 금지 규칙을 넣었지만 한 번 더 나왔다.
- 실제 한국어 음성의 받아쓰기 정확도는 아직 재지 못했다.

## 감수하는 단점

- 녹음이 외부 서비스로 나간다. 서비스마다 전송 위치, 학습 사용, 보관 기간, 삭제 방법을 확인하고 개인정보처리방침에 적는다. 해외로 보내면 국외 이전 고지 요건을 확인한다. 출처: [개인정보 보호법 제28조의8](https://www.law.go.kr/lsLinkCommonInfo.do?lsJoLnkSeq=1029332483)
- 시험 대상 네 곳 기준으로 3시간 회의 한 번의 글 변환에 최대 3,600원(CLOVA, 부가세 별도)이 든다. 요약 비용은 따로다. 무료 한도는 시험 비용을 보고 정한다.
- 화면이 꺼진 녹음은 녹음하는 동안 포그라운드 서비스 알림을 띄워야 한다(알림 권한을 거절하면 알림창 대신 작업 관리자에만 보인다).

## 다시 검토할 조건

- Claude API가 오디오 입력을 지원하면 변환 단계를 합칠지 다시 비교한다.
- 사용량이 늘어 외부 서비스 비용이 GPU 서버 비용보다 커지면 직접 실행을 다시 본다.
- 시험 대상이 모두 기준에 못 미치면 대신 넣을 후보(AWS 서울, KT, Speechmatics, ElevenLabs)와 나눠 보내야 하는 후보(OpenAI, Gladia, Deepgram, Google)를 다시 본다.
- KT의 판매 페이지·요금·개인 가입, Groq의 길이 한도와 데이터 정책, ElevenLabs의 녹음 원본 삭제 방법이 확인되면 시험 대상을 다시 고른다.
- 서버를 거치지 않는 구조(기기 안 인식)로 바꿀 이유가 생기면 ML Kit와 기기 안 Whisper를 다시 본다.
