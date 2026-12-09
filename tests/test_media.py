import io
import os
from pathlib import Path

import pytest
from PIL import Image

from immich_people_merge.immich_client import ImmichError
from immich_people_merge.media import CACHE_MAX_BYTES, ImageCache, crop_face


def solid(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, "PNG")
    return out.getvalue()


def near(actual: tuple[int, ...], expected: tuple[int, int, int], tolerance: int = 12) -> bool:
    return all(abs(a - e) <= tolerance for a, e in zip(actual[:3], expected, strict=True))


def test_crop_is_square_jpeg_of_the_requested_size() -> None:
    data = crop_face(solid(200, 100, (200, 30, 30)), (80, 20, 120, 60), (200, 100), 160)
    image = Image.open(io.BytesIO(data))
    assert image.format == "JPEG"
    assert image.size == (160, 160)
    assert near(image.convert("RGB").getpixel((80, 80)), (200, 30, 30), 8)  # type: ignore[arg-type]


def test_crop_scales_the_box_to_the_fetched_image() -> None:
    source = Image.new("RGB", (100, 50), (0, 0, 255))
    source.paste((255, 0, 0), (40, 20, 60, 30))
    out = io.BytesIO()
    source.save(out, "PNG")
    # The stored box is for a 200x100 original, so it covers the red block of the 100x50 fetch.
    data = crop_face(out.getvalue(), (80, 40, 120, 60), (200, 100), 160)
    pixel = Image.open(io.BytesIO(data)).convert("RGB").getpixel((80, 80))
    assert near(pixel, (255, 0, 0), 20)  # type: ignore[arg-type]


def test_crop_outside_the_image_is_gray_and_is_not_shifted() -> None:
    data = crop_face(solid(100, 100, (255, 0, 0)), (0, 0, 20, 20), (100, 100), 160)
    image = Image.open(io.BytesIO(data)).convert("RGB")
    # The square is 28 wide around (10, 10), so its first 4 pixels are outside the image.
    assert near(image.getpixel((2, 2)), (128, 128, 128))  # type: ignore[arg-type]
    assert near(image.getpixel((150, 150)), (255, 0, 0), 20)  # type: ignore[arg-type]
    assert near(image.getpixel((80, 80)), (255, 0, 0), 20)  # type: ignore[arg-type]


def test_crop_entirely_outside_is_all_gray() -> None:
    data = crop_face(solid(10, 10, (255, 0, 0)), (5000, 5000, 5010, 5010), (100, 100), 160)
    assert near(Image.open(io.BytesIO(data)).convert("RGB").getpixel((80, 80)), (128, 128, 128))  # type: ignore[arg-type]


def test_crop_of_a_degenerate_box_still_returns_an_image() -> None:
    data = crop_face(solid(10, 10, (255, 0, 0)), (5, 5, 5, 5), (10, 10), 160)
    assert Image.open(io.BytesIO(data)).size == (160, 160)


def test_crop_of_a_non_image_raises() -> None:
    with pytest.raises(OSError, match="cannot identify"):
        crop_face(b"not an image", (0, 0, 5, 5), (10, 10), 160)


def test_cache_round_trip_and_miss(tmp_path: Path) -> None:
    cache = ImageCache(tmp_path / "faces", 10_000)
    assert cache.get("a.jpg") is None
    cache.put("a.jpg", b"123")
    assert cache.get("a.jpg") == b"123"
    assert cache.total_bytes == 3
    cache.put("a.jpg", b"12345")
    assert cache.total_bytes == 5
    assert [entry.name for entry in (tmp_path / "faces").iterdir()] == ["a.jpg"]


def test_cache_sums_existing_files_and_drops_temp_leftovers(tmp_path: Path) -> None:
    folder = tmp_path / "faces"
    folder.mkdir()
    (folder / "x.jpg").write_bytes(b"1234")
    (folder / "y.jpg").write_bytes(b"123456")
    (folder / "partial.tmp").write_bytes(b"zzz")
    (folder / "sub").mkdir()
    cache = ImageCache(folder, 1000)
    assert cache.total_bytes == 10
    assert not (folder / "partial.tmp").exists()


def test_cache_evicts_oldest_first_down_to_ninety_percent(tmp_path: Path) -> None:
    folder = tmp_path / "faces"
    cache = ImageCache(folder, 100)
    for number in range(10):
        cache.put(f"k{number}.jpg", b"x" * 10)
        os.utime(folder / f"k{number}.jpg", (1000 + number, 1000 + number))
    assert cache.total_bytes == 100
    cache.put("new.jpg", b"y" * 10)
    names = sorted(entry.name for entry in folder.iterdir())
    assert cache.total_bytes == sum((folder / name).stat().st_size for name in names)
    assert cache.total_bytes <= 90
    assert "new.jpg" in names
    assert "k0.jpg" not in names
    assert "k9.jpg" in names


def test_cache_keeps_the_total_under_the_cap_over_many_writes(tmp_path: Path) -> None:
    folder = tmp_path / "faces"
    cache = ImageCache(folder, 1000)
    for number in range(200):
        cache.put(f"face-{number}.jpg", b"z" * 37)
        assert cache.total_bytes <= 1000
    on_disk = sum(entry.stat().st_size for entry in folder.iterdir())
    assert on_disk == cache.total_bytes <= 1000


def test_a_hit_marks_the_entry_recently_used(tmp_path: Path) -> None:
    folder = tmp_path / "faces"
    cache = ImageCache(folder, 40)
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        cache.put(name, b"x" * 10)
        os.utime(folder / name, (1000, 1000))
    assert cache.get("a.jpg") is not None
    assert (folder / "a.jpg").stat().st_mtime > 2000
    cache.put("d.jpg", b"x" * 10)
    cache.put("e.jpg", b"x" * 10)
    assert (folder / "a.jpg").exists()
    assert not (folder / "b.jpg").exists()


@pytest.mark.parametrize("key", ["", "../x", "a/b", ".hidden", "a b"])
def test_cache_refuses_unsafe_keys(tmp_path: Path, key: str) -> None:
    cache = ImageCache(tmp_path, 100)
    with pytest.raises(ValueError, match="cache key"):
        cache.put(key, b"x")
    with pytest.raises(ValueError, match="cache key"):
        cache.get(key)


def test_cache_needs_a_positive_bound_and_a_failed_write_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError, match="max_bytes"):
        ImageCache(tmp_path, 0)
    cache = ImageCache(tmp_path / "c", 100)

    def fail(_source: object, _target: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        cache.put("a.jpg", b"x")
    assert list((tmp_path / "c").iterdir()) == []
    assert cache.total_bytes == 0


def test_default_bound_is_two_gibibytes() -> None:
    assert CACHE_MAX_BYTES == 2 * 1024**3


@pytest.mark.parametrize("size", [(0, 100), (100, 0), (-5, 100)])
def test_a_non_positive_stored_size_names_the_face(size: tuple[int, int]) -> None:
    with pytest.raises(ImmichError, match="face-7"):
        crop_face(solid(10, 10, (1, 2, 3)), (0, 0, 5, 5), size, 160, "face-7")
