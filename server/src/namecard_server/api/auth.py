"""요청한 사용자 확인.

임시 처리: 구글 로그인을 붙이기 전까지는 개발 환경(environment == "dev")에서만 시험 사용자를 쓴다.
다른 환경에서는 보호된 주소가 모두 401이다. 구글 로그인을 붙이면 이 파일의 current_user를 바꾼다.
"""

from fastapi import Header, HTTPException, Request, status

DEV_DEFAULT_USER = "dev-user"


def current_user(request: Request, x_dev_user: str | None = Header(default=None, max_length=100)) -> str:
    settings = request.app.state.settings
    if settings.environment != "dev":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="로그인이 필요합니다")
    # 개발 환경에서만: X-Dev-User 헤더로 다른 시험 사용자를 흉내 낼 수 있다
    return x_dev_user or DEV_DEFAULT_USER
