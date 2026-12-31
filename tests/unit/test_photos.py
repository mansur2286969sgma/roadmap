import io

import pytest
from PIL import Image

from app.services import photos
from app.services.photos import MAX_SIDE, THUMB_SIDE, photo_file, process_image


def jpeg_with_exif(width=2400, height=1200, orientation=None) -> bytes:
    image = Image.new("RGB", (width, height), (120, 90, 60))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # camera make
    exif[0x0110] = "PhoneModel"
    if orientation:
        exif[0x0112] = orientation
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (54.0, 52.0, 30.0)
    gps[3], gps[4] = "E", (69.0, 9.0, 0.0)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif)
    return buffer.getvalue()


def test_metadata_is_removed_and_size_is_limited():
    full, thumb, width, height = process_image(jpeg_with_exif())
    assert (width, height) == (MAX_SIDE, MAX_SIDE // 2)
    with Image.open(io.BytesIO(full)) as result:
        assert result.format == "JPEG"
        assert len(result.getexif()) == 0
        assert "exif" not in result.info
    with Image.open(io.BytesIO(thumb)) as small:
        assert max(small.size) == THUMB_SIDE
    assert b"PhoneModel" not in full


def test_exif_orientation_is_applied():
    _, _, width, height = process_image(jpeg_with_exif(800, 400, orientation=6))
    assert (width, height) == (400, 800)


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"", "пустой"), (b"not an image", "прочитать"), (b"x" * (10 * 1024 * 1024 + 1), "10 МБ")],
)
def test_bad_uploads_are_rejected(data, message):
    with pytest.raises(ValueError, match=message):
        process_image(data)


def test_gif_is_not_accepted():
    buffer = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buffer, "GIF")
    with pytest.raises(ValueError, match="JPG, PNG"):
        process_image(buffer.getvalue())


@pytest.mark.parametrize("key", ["../etc/passwd", "abc", "Z" * 32])
def test_photo_keys_cannot_escape_storage(key):
    with pytest.raises(LookupError):
        photo_file(key, thumb=False)


def test_huge_image_is_rejected_before_decoding(monkeypatch):
    monkeypatch.setattr(photos, "MAX_PIXELS", 100)
    buffer = io.BytesIO()
    Image.new("RGB", (40, 40)).save(buffer, "PNG")
    with pytest.raises(ValueError, match="большое"):
        photos.check_pixels(Image.open(io.BytesIO(buffer.getvalue())))
