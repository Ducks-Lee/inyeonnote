"""내 전자명함 사진을 저장할 모양으로 다시 만드는 부품(Pillow).

올린 그림을 끝까지 풀어 본 뒤 새 JPEG로 다시 저장한다. 다시 저장하면 원본의 메타데이터(촬영 위치, 기기 정보 등)는
하나도 따라오지 않는다.
"""

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from namecard_server.exchanges.domain import MAX_PHOTO_PIXELS, PHOTO_EDGE, PhotoRejected

_JPEG_QUALITY = 85


class PillowPhotoProcessor:
    def normalize(self, data: bytes, kind: str) -> bytes:
        try:
            with Image.open(io.BytesIO(data), formats=[kind]) as opened:
                width, height = opened.size
                if width * height > MAX_PHOTO_PIXELS:
                    raise PhotoRejected("photo_too_large", "사진의 픽셀 수가 너무 많습니다")
                if kind == "JPEG":  # 큰 JPEG는 풀 때부터 줄여 읽는다(메모리를 아끼려고)
                    opened.draft("RGB", (PHOTO_EDGE, PHOTO_EDGE))
                opened.load()
                picture = ImageOps.exif_transpose(opened)
                # 먼저 가운데 정사각형으로 자르고 줄인 뒤 색을 바꾼다. 원본 크기로 큰 그림을 여러 장 만들지 않게
                size = min(picture.size)
                left, top = (picture.width - size) // 2, (picture.height - size) // 2
                square = picture.crop((left, top, left + size, top + size))
                if size > PHOTO_EDGE:
                    square = square.resize((PHOTO_EDGE, PHOTO_EDGE), Image.Resampling.LANCZOS)
                if square.mode in ("RGBA", "LA", "P", "PA"):  # 투명한 부분(로고 등)은 흰 바탕 위에 놓는다
                    rgba = square.convert("RGBA")
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.getchannel("A"))
                    square = background
                else:
                    square = square.convert("RGB")
                out = io.BytesIO()
                square.save(out, format="JPEG", quality=_JPEG_QUALITY, optimize=True)
                return out.getvalue()
        except PhotoRejected:
            raise
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as e:
            raise PhotoRejected("unsupported_photo", "사진을 읽을 수 없습니다") from e
