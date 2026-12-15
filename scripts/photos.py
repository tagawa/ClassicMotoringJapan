"""Event and make-page photos: the metadata check, the crops, and the files the pages use."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, IptcImagePlugin

from settings import SHARE_SIZE

# Photos (spec 4.10): data/photos/<slug>.jpg, one per event, faces already blurred.
PHOTOS_DIR = "photos"
# Each written as JPEG and WebP. 1080 is for 3x phones, which need 1074px on a 390px screen
# and would otherwise take the 1440 (spec 4.10).
PHOTO_WIDTHS = (720, 1080, 1440)
PHOTO_MIN_WIDTH = PHOTO_WIDTHS[-1]
# The width every img tag names, for a browser without srcset.
IMG_WIDTH = 720
PHOTO_QUALITY = 80
# Make-page photos (spec 4.12) keep their own shape, between these two ratios; a wider one is
# cropped to the widest, since a panorama shows a car as a strip.
CAR_PHOTOS_DIR = "photos/cars"
CAR_RATIO_MIN = (4, 3)
CAR_RATIO_MAX = (2, 1)
# A make page's photos after the first (spec 4.12): cropped to one shape so a row lines up, at
# the widths one per row on a phone or two side by side need.
GRID_RATIO = (3, 2)
GRID_WIDTHS = (360, 720, 1080)
# A make page's photo as a thumbnail on /cars/ (spec 5), in that photo's shape at this height and
# twice it for 2x and 3x screens; a 4:3 crop cut off cars' noses and tails (owner, 2026-12-15).
# JPEG only: at this size WebP saved nothing (measured 2026-11-27).
THUMB_HEIGHT = 48
# Event photos (spec 4.10) aim for 2:1, but one already between these two ratios keeps its
# shape, for a picture a 2:1 crop would spoil (owner, 2026-11-30).
EVENT_RATIO_MIN = (16, 9)
EVENT_RATIO_MAX = (16, 7)
CREDIT_FIELDS = ("credit", "license", "source_url")
# Licences that allow cropping and need no more than a credit. ND forbids the crop; NC is
# left out so the question of what counts as commercial never has to be answered.
PHOTO_LICENSES = {
    "CC0 1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "CC BY 2.0": "https://creativecommons.org/licenses/by/2.0/",
    "CC BY 3.0": "https://creativecommons.org/licenses/by/3.0/",
    "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/",
    "CC BY-SA 2.0": "https://creativecommons.org/licenses/by-sa/2.0/",
    "CC BY-SA 3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
    "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
}


def _open_photo(path: Path) -> Image.Image:
    """The photo as RGB, keeping only its colour profile. tools/photo.py has already turned it."""
    with Image.open(path) as raw:
        icc = raw.info.get("icc_profile")
        img = raw.convert("RGB")
    img.info = {"icc_profile": icc} if icc else {}
    return img


def photo_metadata(path: Path) -> list[str]:
    """The kinds of metadata a JPEG still carries: EXIF, XMP, IPTC, comment, in that order.

    Each can hold the GPS position, the camera's serial number or the photographer's name;
    a comment is plain text, which some cameras and editors fill with a name or a place.
    tools/photo.py removes them all, and tools/pending.py and the build both call this.
    """
    with Image.open(path) as img:
        found = []
        if img.info.get("exif") or len(img.getexif()):
            found.append("EXIF")
        if img.info.get("xmp") or "XML:com.adobe.xmp" in img.info:
            found.append("XMP")
        if img.info.get("photoshop") or IptcImagePlugin.getiptcinfo(img):
            found.append("IPTC")
        if img.info.get("comment"):
            found.append("comment")
    return found


def photos_with_metadata(data_dir: Path) -> list[str]:
    """One line per photo in data/photos/ still carrying metadata, for tools/pending.py."""
    return [f"{p.relative_to(data_dir).as_posix()} carries {', '.join(kinds)}: run it through tools/photo.py"
            for p in sorted((data_dir / PHOTOS_DIR).rglob("*.jpg")) if (kinds := photo_metadata(p))]


def _crop(img: Image.Image, ratio_w: int, ratio_h: int) -> Image.Image:
    """The largest centred crop of img in the ratio ratio_w:ratio_h."""
    w, h = img.size
    if w * ratio_h > h * ratio_w:
        nw = h * ratio_w // ratio_h
        left = (w - nw) // 2
        return img.crop((left, 0, left + nw, h))
    nh = w * ratio_h // ratio_w
    top = (h - nh) // 2
    return img.crop((0, top, w, top + nh))


# Saved without exif=, so nothing the camera wrote (GPS included) reaches the site. The colour
# profile stays: it holds no personal data, and a phone's Display P3 shot would otherwise come
# out duller.
def _save_jpeg(img: Image.Image, path: Path, icc: bytes | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    extra = {"icc_profile": icc} if icc else {}
    img.save(path, "JPEG", quality=PHOTO_QUALITY, optimize=True, progressive=True, **extra)


def _save_webp(img: Image.Image, path: Path, icc: bytes | None) -> None:
    # Method 6 saved about 5% more but took 2.4 times as long, paid on every build and test run.
    path.parent.mkdir(parents=True, exist_ok=True)
    extra = {"icc_profile": icc} if icc else {}
    img.save(path, "WEBP", quality=PHOTO_QUALITY, method=4, **extra)


def _sources(stem: str, height: int, widths: tuple[int, ...] = PHOTO_WIDTHS) -> dict:
    """A photo's files, relative to the site root: the JPEG img and the WebP source."""
    return {"src": f"{stem}-{IMG_WIDTH}.jpg",
            "srcset": [(f"{stem}-{w}.jpg", w) for w in widths],
            "webp_srcset": [(f"{stem}-{w}.webp", w) for w in widths],
            "width": IMG_WIDTH, "height": height}


def _write_widths(img: Image.Image, out_dir: Path, stem: str, icc: bytes | None,
                  widths: tuple[int, ...] = PHOTO_WIDTHS) -> None:
    for w in widths:
        sized = img.resize((w, round(w * img.height / img.width)), Image.LANCZOS)
        _save_jpeg(sized, out_dir / f"{stem}-{w}.jpg", icc)
        _save_webp(sized, out_dir / f"{stem}-{w}.webp", icc)


def _write_share(img: Image.Image, path: Path, icc: bytes | None) -> None:
    _save_jpeg(_crop(img, *SHARE_SIZE).resize(SHARE_SIZE, Image.LANCZOS), path, icc)


def _credit(ph: dict) -> dict:
    return {"credit": ph.get("credit"), "license": ph.get("license"),
            "license_url": PHOTO_LICENSES.get(ph.get("license")), "source_url": ph.get("source_url")}


def _linked_cars(car_photos: dict, make_pages: dict):
    """Each make-page photo with the car as its caption names it and the make page it is on."""
    for item in (item for items in car_photos.values() for item in items):
        ph = item["data"]
        if ph["make"] in make_pages:
            yield ph, {"car_year": ph.get("car_year"), "car": f"{ph['make']} {ph['model']}",
                       "path": make_pages[ph["make"]]}


def photo_car(photo: dict, car_photos: dict, make_pages: dict) -> dict | None:
    """The car in an event's photo, when it is a make page's photo given by car_photo (spec 4.10)."""
    file = photo.get("car_photo")
    return next((car for ph, car in _linked_cars(car_photos, make_pages) if file and ph["file"] == file), None)


def event_photo_size(w: int, h: int) -> tuple[int, int]:
    """An event photo's size as shown: kept between EVENT_RATIO_MIN and EVENT_RATIO_MAX, else cropped to 2:1."""
    (aw, ah), (bw, bh) = EVENT_RATIO_MIN, EVENT_RATIO_MAX
    if w * ah >= h * aw and w * bh <= h * bw:
        return w, h
    return (h * 2, h) if w > h * 2 else (w, w // 2)


def event_photo_problem(w: int, h: int) -> str | None:
    """Why an event photo of w x h cannot be used, or None. The build and tools/photo.py both ask."""
    shown_w, _ = event_photo_size(w, h)
    # The hero may be cropped and the share image is 1200x630, so both have to fit.
    if shown_w < PHOTO_MIN_WIDTH or h < SHARE_SIZE[1]:
        cropped = f", {shown_w} wide once cropped to 2:1," if shown_w != w else ""
        return (f"{w}x{h}{cropped} is too small. It needs at least {PHOTO_MIN_WIDTH} wide "
                f"and {SHARE_SIZE[1]} high, so the page stays sharp on a high-density screen")
    return None


def event_photos(events: dict, car_photos: dict, data_dir: Path) -> dict:
    """Each event's photo as {"data", "src", "size"}. One named by car_photo is that make-page photo's
    file, alt text, year and credit, so a picture shown in both places is described once."""
    by_file = {item["data"]["file"]: item for items in car_photos.values() for item in items}
    found = {}
    for slug, ev in sorted(events.items()):
        ph = ev.get("photo")
        if not ph:
            continue
        if "car_photo" in ph:
            item = by_file[ph["car_photo"]]
            data = {k: item["data"][k] for k in ("alt_en", "year", *CREDIT_FIELDS) if k in item["data"]}
            found[slug] = {"data": {**data, "car_photo": ph["car_photo"]},
                           "src": data_dir / CAR_PHOTOS_DIR / f"{ph['car_photo']}.jpg", "size": item["size"]}
        else:
            src = data_dir / PHOTOS_DIR / f"{slug}.jpg"
            with Image.open(src) as img:
                found[slug] = {"data": ph, "src": src, "size": img.size}
    return found


def edition_cars(car_photos: dict, make_pages: dict) -> dict:
    """The make-page photos taken at each edition, keyed (event, edition), for its page's list (spec 4.12)."""
    found = {}
    for ph, car in _linked_cars(car_photos, make_pages):
        if ph.get("edition"):
            found.setdefault((ph["event"], ph["edition"]), []).append(
                ((ph["make"], ph["model"], ph.get("car_year") or 0), car))
    return {key: [car for _, car in sorted(pairs, key=lambda p: p[0])] for key, pairs in found.items()}


def photo_info(slug: str, item: dict | None, car: dict | None = None) -> dict | None:
    """What the templates need for an event's photo (an event_photos item). Paths are relative to the site root."""
    if not item:
        return None
    ph, (w, h) = item["data"], event_photo_size(*item["size"])
    own = "credit" not in ph
    return {"alt": ph["alt_en"], "year": ph["year"], "own": own, "stem": f"static/photos/{slug}", "car": car,
            **_sources(f"static/photos/{slug}", round(IMG_WIDTH * h / w)), **_credit(ph),
            # A link preview has no room for the credit a licence asks for, so only the
            # site's own photos are ever shared that way.
            "share": f"static/photos/{slug}-share.jpg" if own else None}


def car_photo_size(w: int, h: int) -> tuple[int, int]:
    """A make-page photo's size once anything wider than CAR_RATIO_MAX is cropped to it."""
    rw, rh = CAR_RATIO_MAX
    return (h * rw // rh, h) if w * rh > h * rw else (w, h)


def car_photo_problem(w: int, h: int) -> str | None:
    """Why a make-page photo of w x h cannot be used, or None. The build and tools/photo.py both ask."""
    rw, rh = CAR_RATIO_MIN
    if w * rh < h * rw:
        return (f"{w}x{h} is {w / h:.2f}:1. Make-page photos are landscape, from {rw}:{rh} "
                f"({rw / rh:.2f}:1) to {CAR_RATIO_MAX[0]}:{CAR_RATIO_MAX[1]}")
    cw, ch = car_photo_size(w, h)
    if cw < PHOTO_MIN_WIDTH:
        cropped = f", {cw}x{ch} once cropped to 2:1," if (cw, ch) != (w, h) else ""
        return (f"{w}x{h}{cropped} is too small. It needs at least {PHOTO_MIN_WIDTH} wide, "
                f"so the page stays sharp on a high-density screen")
    return None


def car_photo_info(item: dict, rows: list[dict], events: dict) -> dict:
    """What a make page needs for its photo; rows are in the page's language, for the caption's link."""
    ph, (w, h) = item["data"], car_photo_size(*item["size"])
    stem, own = f"static/photos/cars/{ph['file']}", "credit" not in ph
    row = next((r for r in rows if r["slug"] == ph.get("event") and r["id"] == ph.get("edition")
                and r["has_page"]), None)
    return {"alt": ph["alt_en"], "own": own, "stem": stem,
            **_sources(stem, round(IMG_WIDTH * h / w)), **_credit(ph),
            "share": f"{stem}-share.jpg" if own else None,
            "car_year": ph.get("car_year"), "car": f"{ph['make']} {ph['model']}",
            "ev": events.get(ph.get("event")), "year": ph.get("year"), "row": row,
            "make": ph["make"], "thumb": {"src": f"{stem}-thumb-1x.jpg", "src_2x": f"{stem}-thumb-2x.jpg",
                                          "width": round(THUMB_HEIGHT * w / h), "height": THUMB_HEIGHT}}


def car_grid_info(item: dict, rows: list[dict], events: dict) -> dict:
    """What a make page needs for a photo under "Photos": the caption of car_photo_info, the 3:2 files."""
    info = car_photo_info(item, rows, events)
    height = IMG_WIDTH * GRID_RATIO[1] // GRID_RATIO[0]
    return {**info, **_sources(f"{info['stem']}-grid", height, GRID_WIDTHS), "share": None}


def write_car_grid_photo(item: dict, data_dir: Path, out_dir: Path) -> None:
    img = _open_photo(data_dir / CAR_PHOTOS_DIR / f"{item['data']['file']}.jpg")
    _write_widths(_crop(img, *GRID_RATIO), out_dir, f"{car_photo_info(item, [], {})['stem']}-grid",
                  img.info.get("icc_profile"), GRID_WIDTHS)


def write_car_photo(item: dict, data_dir: Path, out_dir: Path) -> None:
    info = car_photo_info(item, [], {})
    img = _open_photo(data_dir / CAR_PHOTOS_DIR / f"{item['data']['file']}.jpg")
    icc = img.info.get("icc_profile")
    shown = _crop(img, *CAR_RATIO_MAX) if car_photo_size(*img.size) != img.size else img
    _write_widths(shown, out_dir, info["stem"], icc)
    if info["share"]:
        _write_share(img, out_dir / info["share"], icc)
    # The 2x file is exactly twice the 1x one, so a 2x screen draws it at the size the tag names.
    for scale in (1, 2):
        sized = shown.resize((info["thumb"]["width"] * scale, THUMB_HEIGHT * scale), Image.LANCZOS)
        _save_jpeg(sized, out_dir / f"{info['stem']}-thumb-{scale}x.jpg", icc)


def write_photo(slug: str, item: dict, out_dir: Path) -> None:
    info = photo_info(slug, item)
    img = _open_photo(item["src"])
    icc = img.info.get("icc_profile")
    shown = img if event_photo_size(*img.size) == img.size else _crop(img, 2, 1)
    _write_widths(shown, out_dir, info["stem"], icc)
    if info["share"]:
        _write_share(img, out_dir / info["share"], icc)
