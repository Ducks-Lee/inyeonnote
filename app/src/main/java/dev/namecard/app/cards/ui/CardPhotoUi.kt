package dev.namecard.app.cards.ui

import android.graphics.BitmapFactory
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import dev.namecard.app.cards.data.CardPhotoCache
import dev.namecard.app.cards.domain.Card
import dev.namecard.app.shared.squarePhotoJpeg
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

// 화면 계층: 명함 사진. 목록의 작은 동그라미와 명함 화면의 사진 칸([사진 고르기]/[사진 바꾸기], [사진 지우기]).

/** 명함 사진을 동그랗게 그린다. 사진이 없으면 아무것도 그리지 않고, 받는 동안에는 빈 동그라미를 그린다. */
@Composable
fun CardPhotoImage(card: Card, photos: CardPhotoCache?, size: Dp, modifier: Modifier = Modifier) {
    val photoId = card.photoId ?: return
    if (photos == null) return
    val bitmap by produceState<ImageBitmap?>(null, card.id, photoId) {
        value = photos.get(card.id, photoId)?.let { jpeg ->
            withContext(Dispatchers.Default) { BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size)?.asImageBitmap() }
        }
    }
    val shape = modifier.size(size).clip(CircleShape)
    val shown = bitmap
    if (shown == null) {
        Box(shape.background(MaterialTheme.colorScheme.surfaceVariant))
    } else {
        Image(shown, contentDescription = "명함 사진", modifier = shape, contentScale = ContentScale.Crop)
    }
}

/** 명함 화면 위쪽의 사진 칸. 사진 고르기 창은 고른 그림 하나만 넘겨 주어 저장소 권한이 필요 없다. */
@Composable
fun CardPhotoSection(card: Card, state: CardDetailState, photos: CardPhotoCache?, viewModel: CardDetailViewModel) {
    val context = LocalContext.current
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) viewModel.changePhoto { withContext(Dispatchers.IO) { squarePhotoJpeg(context, uri) } }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(16.dp), verticalAlignment = Alignment.CenterVertically) {
        CardPhotoImage(card, photos, 88.dp)
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(
                    onClick = { picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                    enabled = !state.photoBusy,
                ) { Text(if (card.photoId == null) "사진 고르기" else "사진 바꾸기") }
                if (card.photoId != null) {
                    TextButton(onClick = viewModel::removePhoto, enabled = !state.photoBusy) { Text("사진 지우기") }
                }
            }
            when {
                state.photoBusy -> Text("사진을 올리는 중입니다", style = MaterialTheme.typography.bodySmall)
                state.photoError != null -> Text(state.photoError, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                state.photoMessage != null -> Text(state.photoMessage, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}
