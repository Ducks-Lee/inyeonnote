# 인연노트 작업 안내

- 기능별로 고칠 코드와 읽을 문서: [docs/README.md](docs/README.md). 작업 전에 이 표에서 위치를 찾는다.
- 구조: 모듈러 모놀리식([결정 기록 008](docs/decisions/008-code-structure.md)). 서버는 `server/src/namecard_server/<모듈>/`과 `shared/`, 앱은 `app/src/main/java/dev/namecard/app/<기능>/`.
  - 모듈 안: 표현 → 응용 → 도메인, 인프라 → 도메인. 다른 모듈은 공개 인터페이스(`__init__.py`의 `__all__`)로만 부른다. `shared`는 기능 모듈을 부르지 않는다.
  - 위반은 `server/tests/test_layers.py`가 잡는다.
- 새 모듈을 만들면 `docs/README.md`에 모듈 절을 추가한다. 빠지면 `server/tests/test_routing_doc.py`가 실패한다.
- 표 구조 변경: `<모듈>/migrations/`에 번호 붙은 SQL. 번호는 모든 모듈을 통틀어 겹치지 않게 한다. `docs/database.md`도 고친다.
- 확인 명령
  - 서버: `cd server; uv run pytest` (PostgreSQL 시험 DB `namecard_test`를 쓴다. 건너뜀 0이어야 한다)
  - 앱: `cd app; .\gradlew.bat testDebugUnitTest assembleDebug`
  - 문서 HTML: `uv run --with markdown python docs/build_html.py`
  - 그림: 문서 그림(`docs/images/<폴더>/*.svg`)은 `docs/diagrams/draw/`의 그리기 코드를 고친 뒤 `uv run --with pillow python docs/diagrams/draw/build.py`로 다시 만든다. `--png <폴더>`를 붙여 PNG로 찍어 겹침과 빈칸을 눈으로 확인한다. 손그림 5개(전체 구성도, 사용자 여정 등, 목록은 `docs/README.md`)는 SVG를 직접 고친다
  - 그림 초안: 흐름과 글은 `docs/diagrams/<폴더>/*.mmd`(mermaid)에서 먼저 맞춘다. `uv run --with markdown python docs/render_diagrams.py`는 임시 폴더에 미리보기만 그린다. 초안을 바꿨으면 그리기 코드에도 옮긴다
- `server/.env`에는 DB 비밀번호가 있다. 읽어서 출력하거나 복사하지 않는다.
- 문서는 쉬운 한국어로 쓴다. 한 줄에 물결표를 두 번 이상 쓰지 않는다.
