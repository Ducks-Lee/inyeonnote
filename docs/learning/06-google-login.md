# 구글 로그인과 신원 증명 확인

## 이 프로젝트에서 어디에 쓰나

사용자는 구글 계정 하나로 로그인한다. 앱은 구글에서 신원 증명을 받아 서버로 보내고, 서버가 그것이 진짜인지 확인한 뒤 서버 자체의 로그인 정보를 발급한다.

서버 쪽은 계정 모듈(`server/src/namecard_server/accounts/`)에 있다. 구글 토큰 검증은 `infra/google.py`, 가입과 로그인 토큰 발급은 `application.py`에 있다. 앱의 로그인 화면은 아직 없다.

## 핵심 개념

1. **신원 증명(ID 토큰)**: 구글이 서명한 짧은 문자열. "이 사람은 이 구글 계정의 주인이다"를 담는다.
2. **Credential Manager**: 안드로이드의 기본 로그인 기능. 구글 계정 선택 창을 띄우고 신원 증명을 돌려준다.
3. **서버에서 반드시 확인**: 앱이 보낸 값은 위조될 수 있다. 서버는 서명, 발급 대상(클라이언트 ID), 만료 시각을 확인한다. 구글이 제공하는 라이브러리가 이 일을 해 준다.
4. **서버 자체 로그인 정보**: 확인이 끝나면 서버가 자기 로그인 정보를 발급하고, 평소 요청은 그것만 쓴다. 앱이 서버 로그인 정보를 새로 받아야 할 때(처음 로그인, 로그인 정보가 만료된 뒤 다시 로그인)마다 구글 신원 증명을 다시 확인한다.
5. **사용자 고유 번호(`sub`)**: 이메일은 바뀔 수 있으므로 구글이 주는 고유 번호로 사용자를 찾는다. 이 번호를 로그인 수단 표에 저장한다.
6. **사전 준비**: 구글 클라우드 프로젝트에서 클라이언트 ID 두 개를 만든다. 프로젝트에 권한이 있는 사람이 할 수 있다.
   - 웹 클라이언트 ID: 앱의 `setServerClientId`와 서버의 확인 대상(audience)에 **같은 값**을 넣는다.
   - 안드로이드 클라이언트 ID: 앱 패키지 이름과 서명 인증서의 SHA-1 지문을 등록한다. 개발용 빌드와 배포용 빌드는 지문이 다르므로 둘 다 등록한다.
7. **전용 버튼**: 화면에 "구글로 로그인" 버튼을 따로 둘 때는 `GetSignInWithGoogleOption`을 쓴다. 아래 예시는 계정 선택 창을 바로 띄우는 방식이다.

## 코드 예시

앱: 신원 증명 받기(구글 공식 안내서의 예시를 줄인 것).

```kotlin
val googleIdOption = GetGoogleIdOption.Builder()
    .setFilterByAuthorizedAccounts(false)
    .setServerClientId(WEB_CLIENT_ID)   // 서버의 확인 대상과 같은 웹 클라이언트 ID
    .build()

val request = GetCredentialRequest.Builder()
    .addCredentialOption(googleIdOption)
    .build()

val result = CredentialManager.create(context).getCredential(
    request = request,
    context = activityContext,
)
val credential = result.credential
if (credential is CustomCredential &&
    credential.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL
) {
    val idToken = GoogleIdTokenCredential.createFrom(credential.data).idToken
    // idToken을 서버로 보낸다
}
```

필요한 라이브러리: `androidx.credentials:credentials`, `androidx.credentials:credentials-play-services-auth`, `com.google.android.libraries.identity.googleid:googleid`. 버전은 공식 안내서의 최신 값을 쓴다.

서버: 신원 증명 확인.

```python
from google.auth.transport import requests
from google.oauth2 import id_token

def verify_google(token: str, client_id: str) -> str:
    info = id_token.verify_oauth2_token(token, requests.Request(), client_id)
    return info["sub"]  # 구글 사용자 고유 번호
```

## 더 볼 공식 문서

- [Credential Manager로 구글 로그인 구현](https://developer.android.com/identity/sign-in/credential-manager-siwg-implementation)
- [서버에서 구글 신원 증명 확인](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token)
- [기술 결정 기록: 구글 로그인](../decisions/007-google-login.md)
