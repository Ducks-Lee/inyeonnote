package dev.namecard.app.cards.data

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import androidx.core.content.FileProvider
import dev.namecard.app.cards.domain.ExportFile
import java.io.File
import java.io.IOException
import java.util.UUID

// 인프라 계층: 만든 내보내기 파일을 폰에 쓰거나 다른 앱으로 넘긴다. 파일은 우리 서버를 거치지 않는다.

/** 이 앱 전용 FileProvider. 다른 라이브러리가 기본 FileProvider를 등록해도 매니페스트가 충돌하지 않게 따로 둔다. */
class ExportFileProvider : FileProvider()

/** 저장을 마친 결과. count는 파일에 들어간 명함 수. */
class SaveResult(val count: Int)

/** 저장 실패. partialLeft는 사용자가 고른 곳에 빈 파일이 남았을 수 있는지(지우기를 지원하지 않는 저장 위치). */
class ExportFailed(message: String, val partialLeft: Boolean, cause: Throwable? = null) : Exception(message, cause)

class ExportFileStore(private val context: Context) {
    private val shareRoot: File get() = File(context.cacheDir, SHARE_DIR)

    // 저장 위치 고르기 화면에 다녀오는 사이 앱이 종료돼도 파일을 잃지 않도록 미리 써 두는 폴더(다른 앱에 열지 않음)
    private val pendingDir: File get() = File(context.filesDir, PENDING_DIR)

    /** 저장 위치 고르기 화면을 띄우기 전에 파일을 앱 전용 폴더에 써 둔다. 앞서 남은 파일은 지운다. */
    fun stagePending(file: ExportFile) {
        clearPending()
        val dir = pendingDir.apply { mkdirs() }
        File(dir, "${file.count}_${file.fileName}").writeBytes(file.bytes)
    }

    fun clearPending() {
        pendingDir.listFiles()?.forEach { it.delete() }
    }

    /**
     * 써 둔 파일을 사용자가 고른 곳에 쓴다. 다 쓰면 써 둔 파일을 지운다.
     * 써 둔 파일이 없거나 쓰다가 실패하면(저장 공간 부족 등) 사용자가 만든 빈 파일을 지우고 [ExportFailed]를 던진다.
     */
    fun writePendingTo(uri: Uri): SaveResult {
        val staged = pendingDir.listFiles()?.firstOrNull()
        try {
            if (staged == null) throw IOException("만든 파일을 찾지 못했습니다. 다시 내보내 주세요")
            val out = context.contentResolver.openOutputStream(uri, "wt") ?: throw IOException("파일을 열 수 없습니다")
            out.use { it.write(staged.readBytes()) }
        } catch (e: Exception) {
            val deleted = runCatching { DocumentsContract.deleteDocument(context.contentResolver, uri) }.getOrDefault(false)
            throw ExportFailed(e.message ?: "파일을 쓰지 못했습니다", partialLeft = !deleted, cause = e)
        }
        val count = staged.name.substringBefore('_').toIntOrNull() ?: 0
        clearPending()
        return SaveResult(count)
    }

    /**
     * 다른 앱으로 보낼 공유 창(chooser)을 만든다.
     * 앱 임시 폴더에 쓰고, 받는 앱에는 읽기 권한을 잠깐 주는 content 주소만 넘긴다.
     * 공유할 때마다 새 하위 폴더를 써서 주소가 겹치지 않게 한다(앞서 받은 앱이 다음 파일을 읽지 못하게).
     * 받는 앱이 다 읽을 시간을 두기 위해 지난번 공유 파일은 다음 공유 때 권한을 거두고 지운다.
     */
    fun shareIntent(file: ExportFile): Intent {
        clearShared()
        val dir = File(shareRoot, UUID.randomUUID().toString()).apply { mkdirs() }
        val target = File(dir, file.fileName)
        try {
            target.writeBytes(file.bytes)
        } catch (e: Exception) {
            dir.deleteRecursively()
            throw e
        }
        val uri = FileProvider.getUriForFile(context, authority(), target)
        val send = Intent(Intent.ACTION_SEND).apply {
            type = file.format.mimeType
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        return Intent.createChooser(send, "명함 파일 보내기")
    }

    /** 지난 공유용 임시 파일의 읽기 권한을 거두고 지운다. */
    fun clearShared() {
        shareRoot.walkBottomUp().filter { it.isFile }.forEach { f ->
            runCatching {
                context.revokeUriPermission(FileProvider.getUriForFile(context, authority(), f), Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
        }
        shareRoot.listFiles()?.forEach { it.deleteRecursively() }
    }

    private fun authority() = "${context.packageName}$AUTHORITY_SUFFIX"

    companion object {
        const val SHARE_DIR = "exports"
        const val PENDING_DIR = "pending_export"
        // AndroidManifest의 ExportFileProvider authority와 같아야 한다
        const val AUTHORITY_SUFFIX = ".exports"
    }
}
