"""내 전자명함 사진을 저장할 모양으로 다시 만드는 부품. 공용 부품(shared/photo.py)을 감싸 교환 모듈의 오류로 바꾼다."""

from namecard_server.exchanges.domain import MAX_PHOTO_PIXELS, PHOTO_EDGE, PhotoRejected
from namecard_server.shared.photo import UnusablePhoto, square_jpeg


class PillowPhotoProcessor:
    def normalize(self, data: bytes, kind: str) -> bytes:
        try:
            return square_jpeg(data, kind, edge=PHOTO_EDGE, max_pixels=MAX_PHOTO_PIXELS)
        except UnusablePhoto as e:
            raise PhotoRejected(e.code, e.message) from e
