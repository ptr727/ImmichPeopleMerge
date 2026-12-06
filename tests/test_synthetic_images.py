import numpy as np
from PIL import Image, ImageChops

from immich_people_merge.synthetic import Corpus
from immich_people_merge.synthetic_images import ASSET_SALT, _background, identity_look, render_asset  # pyright: ignore[reportPrivateUsage]


def multi_face_asset(corpus: Corpus) -> int:
    counts = np.bincount(corpus.faces.face_asset)
    return int(np.flatnonzero(counts >= 3)[0])


def test_rendering_is_deterministic(corpus: Corpus) -> None:
    row = multi_face_asset(corpus)
    first = render_asset(corpus, row, 400, 300)
    second = render_asset(corpus, row, 400, 300)
    assert first.size == (400, 300)
    assert ImageChops.difference(first, second).getbbox() is None


def test_a_look_belongs_to_its_identity() -> None:
    assert identity_look(7) == identity_look(7)
    assert len({identity_look(number).skin for number in range(30)}) > 3
    assert len({identity_look(number) for number in range(30)}) == 30
    assert 0.72 <= identity_look(3).aspect <= 0.95


def test_every_face_center_is_its_identitys_skin_tone(corpus: Corpus) -> None:
    row = multi_face_asset(corpus)
    width, height = 800, 600
    image = render_asset(corpus, row, width, height).convert("RGB")
    for face in np.flatnonzero(corpus.faces.face_asset == row):
        x1, y1, x2, y2 = (int(v) for v in corpus.faces.boxes[face])
        image_width, image_height = (int(v) for v in corpus.faces.image_sizes[face])
        center = (round((x1 + x2) / 2 * width / image_width), round((y1 + y2) / 2 * height / image_height))
        skin = identity_look(int(corpus.identity_of_face[face])).skin
        pixel = image.getpixel(center)
        assert isinstance(pixel, tuple)
        assert all(abs(a - b) <= 8 for a, b in zip(pixel, skin, strict=True)), (pixel, skin)


def test_faces_stay_inside_their_boxes(corpus: Corpus) -> None:
    row = multi_face_asset(corpus)
    width, height = 800, 600
    image = render_asset(corpus, row, width, height)
    background = _background(np.random.default_rng([row, ASSET_SALT]), width, height)
    changed = ImageChops.difference(image, background).convert("L").point(lambda value: 255 if value else 0)
    allowed = Image.new("L", (width, height), 0)
    for face in np.flatnonzero(corpus.faces.face_asset == row):
        x1, y1, x2, y2 = (int(v) for v in corpus.faces.boxes[face])
        image_width, image_height = (int(v) for v in corpus.faces.image_sizes[face])
        scale_x, scale_y = width / image_width, height / image_height
        allowed.paste(255, (int(x1 * scale_x) - 2, int(y1 * scale_y) - 2, int(x2 * scale_x) + 3, int(y2 * scale_y) + 3))
    outside = ImageChops.subtract(changed, allowed)
    assert outside.getbbox() is None
    assert changed.getbbox() is not None
