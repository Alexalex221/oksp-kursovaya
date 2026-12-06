import hashlib
import io
import random

from PIL import Image, ImageChops, ImageDraw

SEED = 20261205

COVER_SIZE = (400, 600)
SCAN_SIZE = (1240, 1754)


# Типа генератор случайных чисел для книги
def _rng(kind: str, book_id: int) -> random.Random:
    return random.Random(f"{SEED}:{kind}:{book_id}")


# Нарезает строку на слова
def _words(rng: random.Random, x0: int, x1: int, unit: int) -> list[tuple[int, int]]:
    spans, x = [], x0
    while True:
        width = rng.randint(2, 9) * unit
        if x + width > x1:
            return spans
        spans.append((x, x + width))
        x += width + unit * 2


def _text_line(draw: ImageDraw.ImageDraw, rng: random.Random, x0: int, x1: int, top: int, height: int, color) -> None:
    for a, b in _words(rng, x0, x1, height // 2):
        draw.rectangle((a, top, b, top + height), fill=color)


# Сыпет на картинку мелкий шум
def _with_grain(image: Image.Image, rng: random.Random, amount: int) -> bytes:
    width, height = image.size
    grain = Image.frombytes("L", image.size, rng.randbytes(width * height))
    grain = grain.point(lambda v: v * 2 * amount // 255).convert(image.mode)
    out = io.BytesIO()
    ImageChops.add(image, grain, offset=-amount).save(out, "PNG")
    return out.getvalue()


# Рисует обложку
def cover(book_id: int) -> bytes:
    rng = _rng("cover", book_id)
    width, height = COVER_SIZE
    hue = rng.randrange(360)
    image = Image.new("RGB", COVER_SIZE)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        t = y / (height - 1)
        draw.line((0, y, width, y), fill=f"hsv({hue}, {75 - 20 * t:.0f}%, {30 + 55 * t:.0f}%)")
    x0, x1 = width // 10, width - width // 10
    draw.rectangle((x0, height * 15 // 100, x1, height * 40 // 100), fill="#faf5e8")
    for i in range(3):
        _text_line(draw, rng, x0 + 20, x1 - 20, height * 15 // 100 + 30 + i * 40, 18, "#463e37")
    _text_line(draw, rng, x0 + 20, x1 - 20, height * 82 // 100, 12, "#faf5e8")
    return _with_grain(image, rng, 6)


# Рисует скан страницы
def scan(book_id: int) -> bytes:
    rng = _rng("scan", book_id)
    width, height = SCAN_SIZE
    margin, bottom = width // 10, height - height // 10
    image = Image.new("L", SCAN_SIZE, 242)
    draw = ImageDraw.Draw(image)
    y = height // 10
    for _ in range(2):
        _text_line(draw, rng, width // 3, width - width // 3, y, 28, 45)
        y += 56
    y += 60
    while y < bottom:
        lines = rng.randint(4, 9)
        for i in range(lines):
            if y >= bottom:
                break
            right = width - margin - (rng.randint(0, width // 3) if i == lines - 1 else 0)
            _text_line(draw, rng, margin, right, y, 16, 45)
            y += 34
        y += 34
    return _with_grain(image, rng, 8)


GENERATORS = {"cover": cover, "scan": scan}


#  по виду файла и номеру книги отдаёт тип файла, сами байты и их контрольную сумму.
def make(kind: str, book_id: int) -> tuple[str, bytes, str]:
    data = GENERATORS[kind](book_id)
    return "image/png", data, hashlib.sha256(data).hexdigest()
