"""앱 링크 확인 파일. 안드로이드가 이 파일을 읽어, 이 도메인의 웹 명함 주소를 브라우저 대신 우리 앱으로 열어도 되는지 확인한다.

값은 설정(NAMECARD_ANDROID_PACKAGE, NAMECARD_ANDROID_CERT_SHA256)에서 읽는다. 비어 있으면 404다.
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from namecard_server.shared.config import Settings

router = APIRouter()


def asset_links(settings: Settings) -> list[dict] | None:
    """확인 파일 내용. 패키지 이름이나 인증서 지문이 없으면 None."""
    package = settings.android_package.strip()
    certs = settings.android_cert_list()
    if not package or not certs:
        return None
    return [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {"namespace": "android_app", "package_name": package, "sha256_cert_fingerprints": certs},
        }
    ]


@router.get("/.well-known/assetlinks.json", include_in_schema=False)
def assetlinks(request: Request) -> Response:
    body = asset_links(request.app.state.settings)
    if body is None:
        return Response(status_code=404)
    # 폰이 앱을 설치할 때 읽는다. 패키지 이름과 인증서 지문은 공개 정보다
    return JSONResponse(body, headers={"Cache-Control": "public, max-age=3600"})
