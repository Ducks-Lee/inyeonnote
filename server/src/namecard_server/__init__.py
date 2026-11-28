"""명함 앱 서버.

계층과 의존 방향:
- api/          표현: HTTP 요청을 받아 검증하고 형식을 바꾼다
- application/  응용: 한 작업의 흐름을 조립한다
- domain/       도메인: 규칙과 계산. 다른 계층을 import하지 않는다
- infra/        인프라: 데이터베이스, 외부 API. domain의 인터페이스를 구현한다

api → application → domain, infra → domain
"""

from importlib.metadata import version

__version__ = version("namecard-server")
