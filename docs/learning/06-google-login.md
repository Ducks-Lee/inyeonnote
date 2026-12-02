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

## 구글 클라우드 설정 따라하기

앱 로그인 화면을 만들기 전에 사용자의 구글 계정으로 한 번 해 두는 설정이다.

- 다섯 단계, 30분 안팎이 걸린다.
- 화면의 메뉴 이름은 콘솔 언어 설정에 따라 영어로 보일 수 있어 괄호에 영어 이름을 함께 적었다.
- 아래 내용은 2026-11-28에 공식 문서를 열어 확인했다.

### 1단계. 프로젝트와 앱 정보 만들기

1. [Google Cloud 콘솔](https://console.cloud.google.com/)에서 위쪽 프로젝트 선택 메뉴를 눌러 새 프로젝트를 만든다. 이름은 자유다.
2. 왼쪽 메뉴에서 Google 인증 플랫폼(Google Auth Platform)을 열고, 개요(Overview) 화면의 시작하기(GET STARTED)를 누른다.
3. 입력값
   - 앱 정보: 앱 이름, 사용자 지원 이메일. 로그인 화면에서 사용자에게 보인다.
   - 대상(Audience): **외부(External)** 를 고른다.
   - 연락처 정보: 구글이 프로젝트 관련 알림을 보낼 이메일
4. **개인 모드(Personal)는 고르지 않는다.** 개인 모드 앱은 만든 계정 하나만 로그인할 수 있고, 나중에 외부로 바꿀 수 없다. 바꾸려면 프로젝트를 새로 만들어야 한다.

출처: [Google 인증 플랫폼 시작하기](https://support.google.com/cloud/answer/15544987), [앱 대상 관리](https://support.google.com/cloud/answer/15549945)

### 2단계. 웹 클라이언트 ID 만들기

1. Google 인증 플랫폼의 클라이언트(Clients) 화면에서 클라이언트 만들기를 누른다.
2. 애플리케이션 유형은 **웹 애플리케이션(Web application)**, 이름은 자유다(예: "명함 서버").
3. 승인된 리디렉션 주소 칸은 이 앱에서 쓰지 않는다. 비워 두어도 되는지는 확인 필요다.
4. 만들면 클라이언트 ID와 클라이언트 보안 비밀(Client secret)이 나온다. 이 프로젝트는 **클라이언트 ID만** 쓴다. 보안 비밀은 쓰지 않으며, 어디에도 붙여 넣지 않는다.

이 값이 앱의 `setServerClientId`와 서버의 확인 대상에 함께 들어간다. 구글 신원 증명 안의 대상 값(`aud`)이 앱의 클라이언트 ID 중 하나와 같아야 서버가 받아들인다. 출처: [Credential Manager로 구글 로그인 구현](https://developer.android.com/identity/sign-in/credential-manager-siwg-implementation), [서버에서 구글 신원 증명 확인](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token)

### 3단계. 안드로이드 클라이언트 ID 만들기 (개발용)

1. 클라이언트 화면에서 클라이언트를 하나 더 만든다. 유형은 **Android**다.
2. 패키지 이름: `dev.namecard.app`
3. SHA-1 지문: PowerShell에서 아래 명령을 실행하고, `Variant: debug` 아래의 `SHA1:` 값을 복사한다. 자바 경로를 잡아 주는 첫 줄은 안드로이드 스튜디오에 들어 있는 자바를 쓰기 위한 것이다.

   ```powershell
   $env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
   cd C:\workspace\namecard\app
   .\gradlew.bat signingReport
   ```

4. 설정이 반영되기까지 5분에서 몇 시간이 걸릴 수 있다.

안드로이드 클라이언트는 패키지 이름과 SHA-1로 "이 앱이 진짜 우리 앱인지"를 구글에 알려 준다. 웹 클라이언트와 별도로 꼭 있어야 하는지를 명시한 문장은 Credential Manager 안내서에서 찾지 못했다(확인 필요). 하지만 클라이언트 관리 도움말이 안드로이드 앱에 패키지 이름과 SHA-1을 요구하므로 만들어 둔다. 출처: [OAuth 클라이언트 관리](https://support.google.com/cloud/answer/15549257)

### 4단계. 받은 값 넣기

| 어디 | 무엇을 | 방법 |
|---|---|---|
| 서버 | 웹 클라이언트 ID | `server/.env`에 `NAMECARD_GOOGLE_CLIENT_IDS=<웹 클라이언트 ID>` 한 줄을 넣는다. 여러 개면 쉼표로 구분한다. 넣고 서버를 다시 켠다 |
| 앱 | 웹 클라이언트 ID | `app/local.properties`에 `GOOGLE_WEB_CLIENT_ID=...` 한 줄로 넣는다. `app/build.gradle.kts`가 이 값을 읽어 앱 안의 `BuildConfig.GOOGLE_WEB_CLIENT_ID`로 넘기고, 로그인 연동 코드(앱 `accounts/data/CredentialManagerGoogleSignIn.kt`)가 쓴다. 값이 비어 있으면 로그인 버튼을 눌렀을 때 "앱에 구글 로그인 설정이 없습니다"가 나온다 |

클라이언트 ID는 앱 파일 안에 그대로 들어가 누구나 볼 수 있는 값이라 비밀값은 아니다. 다만 사용자 개인의 구글 클라우드 프로젝트에 묶인 값이라, 저장소에 고정하지 않고 PC마다 두는 `local.properties`(저장소에서 제외됨)를 쓴다.

### 5단계. 공개 상태 정하기

| 시점 | 할 일 |
|---|---|
| 지금(개발 중) | 대상(Audience) 화면의 게시 상태(Publishing status)를 **테스트(Testing)** 로 둔다 |
| 비공개 테스트 전 | Play Console의 출시 > 설정 > 앱 서명 화면에서 **앱 서명 키의 SHA-1**을 찾아, 3단계처럼 안드로이드 클라이언트를 하나 더 만든다. 플레이스토어로 설치한 앱은 이 PC의 개발용 키가 아니라 이 키로 서명되기 때문이다 |
| 정식 출시 전 | 대상 화면에서 앱 게시(Publish app)를 눌러 프로덕션(In production)으로 바꾼다. 로그인 화면에 앱 이름이 보이게 하려면 브랜드 인증을 신청한다 |

테스트 상태에서도 테스터를 일일이 등록할 필요는 없다. 원래 테스트 상태에서는 등록한 테스트 사용자(최대 100명)만 허용되고, 경고가 뜨고, 승인이 7일 뒤 만료된다.

하지만 이름, 이메일, 프로필만 요청하는 구글 로그인은 예외다. 등록하지 않은 사용자도 로그인할 수 있고, 경고가 뜨지 않고, 7일 뒤 만료되지도 않는다. 이 앱은 이 세 가지만 요청한다.

다른 구글 권한(예: 구글 드라이브)을 요청하게 되면 이 예외가 사라진다.

출처: [앱 대상 관리](https://support.google.com/cloud/answer/15549945), [앱 서명](https://developer.android.com/studio/publish/app-signing), [Google 계정으로 로그인 정보](https://developer.android.com/identity/sign-in/credential-manager-siwg), [OAuth 클라이언트 관리](https://support.google.com/cloud/answer/15549257)

### 일회용 번호(nonce)

로그인 화면을 만들 때 넣기로 했다([결정 기록 007](../decisions/007-google-login.md)). 구글 설정에서 따로 할 일은 없다. 앱이 `setNonce()`로 번호를 실어 보내고, 서버가 요청 때의 번호와 신원 증명 속 번호가 같은지 확인한다. 공식 예시는 32바이트 무작위 값을 Base64로 바꿔 쓴다. 출처: [Credential Manager로 구글 로그인 구현](https://developer.android.com/identity/sign-in/credential-manager-siwg-implementation)

## 더 볼 공식 문서

- [Credential Manager로 구글 로그인 구현](https://developer.android.com/identity/sign-in/credential-manager-siwg-implementation)
- [서버에서 구글 신원 증명 확인](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token)
- [기술 결정 기록: 구글 로그인](../decisions/007-google-login.md)
