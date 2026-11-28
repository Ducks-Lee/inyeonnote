package dev.namecard.app.accounts.data

import android.app.Activity
import android.content.Context
import android.content.MutableContextWrapper
import androidx.credentials.ClearCredentialStateRequest
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import androidx.credentials.exceptions.ClearCredentialException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialException
import androidx.credentials.exceptions.NoCredentialException
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.android.libraries.identity.googleid.GoogleIdTokenParsingException
import dev.namecard.app.accounts.domain.AuthError
import dev.namecard.app.accounts.domain.GoogleIdTokenSource

// 데이터 계층(외부 연동): 안드로이드 기본 로그인 기능(Credential Manager)으로 구글 확인증을 받는다.
// 공식 안내서 "Implement Sign in with Google"의 버튼 방식(GetSignInWithGoogleOption)을 따른다.
// 버튼 방식은 기기의 모든 구글 계정을 보여 주고, 계정이 없으면 추가하게 해 준다.

class CredentialManagerGoogleSignIn(context: Context, private val webClientId: String) {
    private val credentialManager = CredentialManager.create(context.applicationContext)

    /** 화면(Activity)에서 계정 선택 창을 띄우는 확인증 공급자를 만든다. 창은 Activity 위에 떠야 한다. */
    fun sourceFor(activity: Activity): GoogleIdTokenSource = GoogleIdTokenSource { nonce -> idToken(activity, nonce) }

    private suspend fun idToken(activity: Activity, nonce: String): String {
        if (webClientId.isBlank()) throw AuthError.Unavailable("앱에 구글 로그인 설정이 없습니다")
        val option = GetSignInWithGoogleOption.Builder(serverClientId = webClientId).setNonce(nonce).build()
        val request = GetCredentialRequest.Builder().addCredentialOption(option).build()
        val result = try {
            // 안내서대로 화면 회전 등으로 Activity가 바뀌어도 메모리가 새지 않게 감싸서 넘긴다
            credentialManager.getCredential(context = MutableContextWrapper(activity), request = request)
        } catch (e: GetCredentialCancellationException) {
            throw AuthError.Cancelled()
        } catch (e: NoCredentialException) {
            throw AuthError.NoGoogleAccount()
        } catch (e: GetCredentialException) {
            throw AuthError.Failed("구글 로그인에 실패했습니다", e)
        }
        val credential = result.credential
        if (credential !is CustomCredential || credential.type != GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL) {
            throw AuthError.Failed("구글 로그인 응답이 예상과 다릅니다")
        }
        return try {
            GoogleIdTokenCredential.createFrom(credential.data).idToken
        } catch (e: GoogleIdTokenParsingException) {
            throw AuthError.Failed("구글 로그인 응답을 읽지 못했습니다", e)
        }
    }

    /** 로그아웃할 때 부른다. 다음 로그인에서 계정 선택 창이 모든 계정을 다시 보여 주게 한다(안내서의 로그아웃 처리). */
    suspend fun clearState() {
        try {
            credentialManager.clearCredentialState(ClearCredentialStateRequest())
        } catch (e: ClearCredentialException) {
            // 지우지 못해도 앱의 로그아웃은 끝난다. 다음 로그인 창에 마지막 계정이 먼저 보일 뿐이다
        }
    }
}
