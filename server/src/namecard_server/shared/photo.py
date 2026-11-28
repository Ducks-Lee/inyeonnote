"""사진을 저장할 모양으로 다시 만드는 공용 부품(Pillow). 내 전자명함 사진과 명함 사진이 함께 쓴다.

올린 그림을 끝까지 풀어 본 뒤 새 JPEG로 다시 저장한다. 다시 저장하면 원본의 메타데이터(촬영 위치, 기기 정보 등)는
하나도 따라오지 않는다. 각 모듈의 인프라 계층이 이 함수를 감싸 자기 모듈의 오류로 바꿔 쓴다.
"""

import io

from PIL import Image, ImageOps, UnidentifiedImageError

_JPEG_QUALITY = 85


class UnusablePhoto(Exception):
    """사진을 쓸 수 없다. code: photo_too_large / unsupported_photo."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# 실제 내용으로 그림 종류를 알아낸다. 올린 사람이 알려 준 종류(Content-Type)는 믿지 않는다
def sniff_photo_type(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def square_jpeg(data: bytes, kind: str, *, edge: int, max_pixels: int) -> bytes:
    """방향 정보를 반영해 세우고, 가운데를 정사각형으로 잘라 edge 이하 JPEG로 다시 만든다.
    투명한 부분(로고 등)은 흰 바탕 위에 놓는다. 읽을 수 없거나 픽셀이 너무 많으면 UnusablePhoto."""
    try:
        with Image.open(io.BytesIO(data), formats=[kind]) as opened:
            width, height = opened.size
            if width * height > max_pixels:
                raise UnusablePhoto("photo_too_large", "사진의 픽셀 수가 너무 많습니다")
            if kind == "JPEG":  # 큰 JPEG는 풀 때부터 줄여 읽는다(메모리를 아끼려고)
                opened.draft("RGB", (edge, edge))
            opened.load()
            picture = ImageOps.exif_transpose(opened)
            # 먼저 가운데 정사각형으로 자르고 줄인 뒤 색을 바꾼다. 원본 크기로 큰 그림을 여러 장 만들지 않게
            size = min(picture.size)
            left, top = (picture.width - size) // 2, (picture.height - size) // 2
            square = picture.crop((left, top, left + size, top + size))
            if size > edge:
                square = square.resize((edge, edge), Image.Resampling.LANCZOS)
            if square.mode in ("RGBA", "LA", "P", "PA"):
                rgba = square.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.getchannel("A"))
                square = background
            else:
                square = square.convert("RGB")
            out = io.BytesIO()
            square.save(out, format="JPEG", quality=_JPEG_QUALITY, optimize=True)
            return out.getvalue()
    except UnusablePhoto:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as e:
        raise UnusablePhoto("unsupported_photo", "사진을 읽을 수 없습니다") from e
