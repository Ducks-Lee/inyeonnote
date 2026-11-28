package dev.namecard.app.exchange.data

import android.content.Context
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel

// 데이터 계층(외부 라이브러리 연동): QR 그리기(zxing)와 QR 읽기(구글 코드 스캐너).
// 구글 코드 스캐너는 구글 플레이 서비스가 카메라 화면을 띄우므로 이 앱에 카메라 권한이 필요 없다.

/** 글을 QR 칸으로 바꾼다. 결과[y][x]가 참이면 검은 칸. 여백(4칸) 포함. */
fun qrModules(text: String): Array<BooleanArray> {
    val hints = mapOf(EncodeHintType.ERROR_CORRECTION to ErrorCorrectionLevel.M, EncodeHintType.MARGIN to 4)
    val matrix = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, 0, 0, hints)
    return Array(matrix.height) { y -> BooleanArray(matrix.width) { x -> matrix.get(x, y) } }
}

/** QR을 읽는다. 읽으면 onText, 사용자가 닫으면 onCancel, 실패하면 onError(사용자에게 보일 문장). */
fun scanQr(context: Context, onText: (String) -> Unit, onCancel: () -> Unit, onError: (String) -> Unit) {
    val options = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
    GmsBarcodeScanning.getClient(context, options).startScan()
        .addOnSuccessListener { code -> code.rawValue?.let(onText) ?: onError("QR 내용을 읽지 못했습니다") }
        .addOnCanceledListener(onCancel)
        .addOnFailureListener { onError("QR 읽기를 열지 못했습니다. 구글 플레이 서비스를 확인해 주세요") }
}
