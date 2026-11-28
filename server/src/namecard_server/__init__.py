"""명함 앱 서버. 모듈러 모놀리식 구조다(docs/decisions/008-code-structure.md).

- cards/    명함 모듈. 다른 곳은 cards/__init__.py(공개 창구)에 내보낸 것만 쓴다
- shared/   여러 모듈이 함께 쓰는 것: 설정, 오류 형식, 개발용 로그인, DB 연결, 마이그레이션 실행기
- main.py   조립: 모듈들을 골라 끼워 앱을 만든다

모듈 안의 계층과 의존 방향: api → application → domain, infra → domain.
규칙은 tests/test_layers.py가 검사한다.
"""

from importlib.metadata import version

__version__ = version("namecard-server")
