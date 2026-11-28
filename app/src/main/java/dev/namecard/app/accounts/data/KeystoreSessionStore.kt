package dev.namecard.app.accounts.data

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import dev.namecard.app.accounts.domain.AuthError
import dev.namecard.app.accounts.domain.Session
import dev.namecard.app.accounts.domain.SessionStore
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.security.KeyStore
import java.time.Instant
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

// 데이터 계층(외부 연동): 서버 로그인 토큰을 폰에 보관한다.
// 안드로이드 키 저장소(AndroidKeyStore)에 만든 AES 키로 암호화해 앱 전용 저장 공간(SharedPreferences)에 둔다.
// 키는 키 저장소 밖으로 꺼낼 수 없어서, 저장 파일만 복사해 가도 토큰을 읽지 못한다.

@Serializable
private data class StoredSession(val token: String, val expiresAt: Long, val displayName: String)

class KeystoreSessionStore(context: Context) : SessionStore {
    private val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    override fun load(): Session? {
        val saved = prefs.getString(KEY_DATA, null) ?: return null
        return try {
            val raw = Base64.decode(saved, Base64.NO_WRAP)
            val iv = raw.copyOfRange(0, IV_BYTES)
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(TAG_BITS, iv))
            val plain = cipher.doFinal(raw, IV_BYTES, raw.size - IV_BYTES).decodeToString()
            val stored = Json.decodeFromString<StoredSession>(plain)
            Session(stored.token, Instant.ofEpochMilli(stored.expiresAt), stored.displayName)
        } catch (e: Exception) {
            // 키가 사라졌거나(앱 데이터 일부만 복원 등) 내용이 깨졌다. 다시 로그인하게 한다
            clear()
            null
        }
    }

    override fun save(session: Session) {
        val saved = try {
            val plain = Json.encodeToString(
                StoredSession.serializer(),
                StoredSession(session.token, session.expiresAt.toEpochMilli(), session.displayName),
            )
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.ENCRYPT_MODE, key())
            val encrypted = cipher.iv + cipher.doFinal(plain.encodeToByteArray())
            prefs.edit().putString(KEY_DATA, Base64.encodeToString(encrypted, Base64.NO_WRAP)).commit()
        } catch (e: Exception) {
            throw AuthError.Failed("로그인 정보를 폰에 저장하지 못했습니다", e)
        }
        if (!saved) throw AuthError.Failed("로그인 정보를 폰에 저장하지 못했습니다")
    }

    override fun clear() {
        if (!prefs.edit().remove(KEY_DATA).commit()) {
            // 저장 파일에서 지우지 못했으면 암호화 키를 지워 남은 사본을 읽을 수 없게 한다
            try {
                KeyStore.getInstance(ANDROID_KEY_STORE).apply { load(null) }.deleteEntry(KEY_ALIAS)
            } catch (e: Exception) {
                // 키도 지우지 못하면 더 할 수 있는 일이 없다. 서버 쪽 토큰은 로그아웃 요청이나 기한으로 무효가 된다
            }
        }
    }

    private fun key(): SecretKey {
        val keyStore = KeyStore.getInstance(ANDROID_KEY_STORE).apply { load(null) }
        (keyStore.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEY_STORE)
        generator.init(
            KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    private companion object {
        const val ANDROID_KEY_STORE = "AndroidKeyStore"
        const val KEY_ALIAS = "namecard_session_key"
        const val PREFS = "namecard_session"
        const val KEY_DATA = "session"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val IV_BYTES = 12
        const val TAG_BITS = 128
    }
}
