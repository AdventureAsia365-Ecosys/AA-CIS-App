"""AA-1486: the picture rules of the agency's planner logo (services/tenant_account/planner_logo.py) and the text rules
of its introduction (tripplanner_site.clean_intro). Pictures are drawn here; no S3, no database."""
from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from services.photos import reject_tag
from services.tenant_account import planner_logo as pl
from services.tenant_account import tripplanner_site as tp

LIM = pl.Limits(logo_max_kb=64, logo_max_side_px=500, logo_render_px=96, intro_max_chars=50)
CLEAR, RED, BLUE = (0, 0, 0, 0), (220, 20, 20, 255), (20, 20, 220, 255)
SVG = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _file(im: Image.Image, fmt: str, **kw) -> bytes:
    out = io.BytesIO()
    im.save(out, fmt, **kw)
    return out.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _half(mode: str = "RGBA", size=(200, 100), left=CLEAR, right=RED) -> Image.Image:
    im = Image.new(mode, size, left[:len(mode)])
    im.paste(right[:len(mode)], (size[0] // 2, 0, size[0], size[1]))
    return im


def _noise(side: int) -> Image.Image:
    return Image.effect_noise((side, side), 90).convert("RGB")


def _stored(logo: pl.Logo) -> Image.Image:
    im = Image.open(io.BytesIO(logo.body))
    im.load()
    return im


def _near(got, want) -> bool:
    return all(abs(a - b) < 40 for a, b in zip(got, want))


def _exif(orientation: int) -> Image.Exif:
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010E] = "zz-private-note"
    return exif


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
async def test_transparency_is_kept_and_the_picture_fits_the_box(fmt):
    logo = await pl.render(_b64(_file(_half(), fmt)), LIM)
    im = _stored(logo)
    assert (im.format, im.mode, im.size) == ("WEBP", "RGBA", (96, 48)) and (logo.width, logo.height) == (96, 48)
    assert im.getpixel((5, 24))[3] == 0 and _near(im.getpixel((90, 24)), RED)


@pytest.mark.asyncio
async def test_a_small_picture_is_not_scaled_up_and_the_same_file_gives_the_same_hash():
    data = _b64(_file(_half(size=(40, 20)), "PNG"))
    one, two = await pl.render(data, LIM), await pl.render(data, LIM)
    assert (one.width, one.height) == (40, 20) and one.sha256 == two.sha256


@pytest.mark.asyncio
async def test_a_jpeg_is_turned_upright_and_its_metadata_is_gone():
    data = _file(_half("RGB", left=BLUE), "JPEG", exif=_exif(6), icc_profile=b"zz-profile" * 20, quality=95)
    assert b"zz-private-note" in data and b"zz-profile" in data
    logo = await pl.render(_b64(data), LIM)
    im = _stored(logo)
    assert im.size == (48, 96)                                       # orientation 6: a quarter turn clockwise
    assert _near(im.getpixel((24, 5)), BLUE) and _near(im.getpixel((24, 90)), RED)
    assert b"zz-" not in logo.body and not im.getexif() and "icc_profile" not in im.info and "xmp" not in im.info


@pytest.mark.asyncio
async def test_a_png_keeps_neither_profile_nor_text():
    logo = await pl.render(_b64(_file(_half(), "PNG", exif=_exif(1), icc_profile=b"zz-profile" * 20)), LIM)
    assert b"zz-" not in logo.body and "icc_profile" not in _stored(logo).info


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["L", "LA", "P", "1", "CMYK", "I;16"])
async def test_every_colour_mode_is_readable(mode):
    if mode == "I;16":
        im = Image.new("I;16", (60, 60), 32768)
    else:
        im = Image.new("L", (60, 60), 128).convert(mode)
    logo = await pl.render(_b64(_file(im, "JPEG" if mode == "CMYK" else "PNG")), LIM)
    pixel = _stored(logo).convert("RGB").getpixel((30, 30))
    assert logo.width == 60 and (mode == "1" or _near(pixel, (128, 128, 128)))


@pytest.mark.asyncio
async def test_a_palette_png_with_a_clear_colour_keeps_it():
    im = Image.new("P", (60, 60), 0)
    im.putpalette([10, 10, 10, 220, 20, 20])
    im.paste(1, (30, 0, 60, 60))
    stored = _stored(await pl.render(_b64(_file(im, "PNG", transparency=0)), LIM))
    assert stored.getpixel((5, 30))[3] == 0 and stored.getpixel((55, 30))[3] == 255


def _refused_files() -> dict[str, tuple[str, str]]:
    png = _file(_half(size=(300, 300)), "PNG")
    noisy = _file(_noise(200), "PNG")
    frames = [_half(size=(20, 20)), _half(size=(20, 20), right=BLUE)]
    return {
        "svg": (_b64(SVG), pl.TYPE_NOT_ALLOWED),
        "gif": (_b64(_file(_half("RGB"), "GIF")), pl.TYPE_NOT_ALLOWED),
        "tiff": (_b64(_file(_half("RGB"), "TIFF")), pl.TYPE_NOT_ALLOWED),
        "empty": ("", pl.TYPE_NOT_ALLOWED),
        "animated png": (_b64(_file(frames[0], "PNG", save_all=True, append_images=frames[1:])), pl.TYPE_NOT_ALLOWED),
        "animated webp": (_b64(_file(frames[0], "WEBP", save_all=True, append_images=frames[1:])),
                          pl.TYPE_NOT_ALLOWED),
        "svg behind a png head": (_b64(b"\x89PNG\r\n\x1a\n" + SVG), pl.UNREADABLE),
        "truncated png": (_b64(noisy[:len(noisy) // 2]), pl.UNREADABLE),
        "truncated jpeg": (_b64(_file(_noise(200), "JPEG")[:3000]), pl.UNREADABLE),
        "data url": ("data:image/png;base64," + _b64(png), pl.UNREADABLE),
        "line breaks": (_b64(png)[:76] + "\n" + _b64(png)[76:], pl.UNREADABLE),
        "not ascii": ("\u00e9" * 8, pl.UNREADABLE),
        "bytes over the limit": (_b64(_file(_noise(200), "PNG")), pl.TOO_LARGE),
        "side over the limit": (_b64(_file(Image.new("RGB", (501, 10)), "PNG")), pl.DIMENSIONS_TOO_LARGE),
        "a bomb": (_b64(_file(Image.new("1", (20000, 20000)), "PNG")), pl.DIMENSIONS_TOO_LARGE),
    }


@pytest.mark.asyncio
async def test_every_refused_file_has_its_code(monkeypatch):
    wide = pl.Limits(1024, LIM.logo_max_side_px, LIM.logo_render_px, LIM.intro_max_chars)
    got, want = {}, {}
    for name, (text, code) in _refused_files().items():
        with pytest.raises(pl.LogoError) as e:
            await pl.render(text, LIM if code == pl.TOO_LARGE else wide)
        got[name], want[name] = e.value.code, code
    assert got == want


@pytest.mark.asyncio
async def test_no_pixel_is_decoded_before_the_checks(monkeypatch):
    monkeypatch.setattr(pl, "render_file", lambda *a: pytest.fail("decoded"))
    with pytest.raises(pl.LogoError):
        await pl.render(_b64(_file(Image.new("RGB", (501, 10)), "PNG")), LIM)
    monkeypatch.setattr(pl.base64, "b64decode", lambda *a, **k: pytest.fail("decoded"))
    with pytest.raises(pl.LogoError) as e:
        await pl.render("A" * (64 * 1024 * 4 // 3 + 8), LIM)
    assert e.value.code == pl.TOO_LARGE


def test_a_file_of_exactly_the_limit_is_read():
    data = b"\x89PNG\r\n\x1a\n".ljust(64 * 1024, b"x")
    assert pl.decode_upload(_b64(data), 64) == data
    with pytest.raises(pl.LogoError):
        pl.decode_upload(_b64(data + b"x"), 64)


def test_the_limits_are_the_settings(monkeypatch):
    assert pl.limits() == pl.Limits(512, 2000, 480, 300)             # the compiled defaults
    monkeypatch.setattr(pl.settings, "get", lambda key, tenant_id=None: {pl.keys.LOGO_MAX_KB: 100}.get(key, 7))
    assert pl.limits().as_view() == {"logo_max_kb": 100, "logo_max_side_px": 7, "intro_max_chars": 7}


def test_the_key_is_random_and_its_url_carries_the_version(monkeypatch):
    monkeypatch.setenv("PHOTO_CDN_BASE", "https://img.example.invalid")
    one, two = pl.new_key(), pl.new_key()
    assert one != two and one.startswith("photos/agency-logos/") and one.endswith("-logo.webp")
    url = pl.view(one, "ab" * 32, 96, 48)["url"]
    assert url == f"https://img.example.invalid/{one[len('photos/'):]}?v=abababababab"
    assert pl.view(one, None, 96, 48) is None and pl.view(None, None, None, None) is None


class FakeS3:
    def __init__(self):
        self.calls = []

    def put_object(self, **kw):
        self.calls.append(("put", kw))

    def get_object_tagging(self, **kw):
        return {"TagSet": []}

    def put_object_tagging(self, **kw):
        self.calls.append(("tag", kw))


@pytest.mark.asyncio
async def test_the_stored_object_the_closing_tag_and_the_edge(monkeypatch):
    s3, dropped = FakeS3(), []
    monkeypatch.setattr(pl, "client", lambda: s3)
    monkeypatch.setenv("PHOTO_BUCKET", "zz-bucket")
    key = pl.new_key()
    pl.put(key, pl.Logo(b"webp", "ab" * 32, 1, 1))
    pl.close(key)
    (op, put), (tag, closed) = s3.calls
    assert (op, put["Bucket"], put["Key"], put["Body"], put["ContentType"]) == ("put", "zz-bucket", key, b"webp",
                                                                                "image/webp")
    assert "Tagging" not in put                                      # the new version is open
    assert tag == "tag" and closed["Tagging"] == {"TagSet": [{"Key": reject_tag.TAG_KEY,
                                                              "Value": reject_tag.TAG_VALUE}]}

    async def invalidate(dist, keys):
        dropped.append((dist, keys))

    monkeypatch.setattr(pl.cdn_invalidation, "invalidate", invalidate)
    monkeypatch.delenv("PHOTO_CDN_DISTRIBUTION_ID", raising=False)
    await pl.forget_edge_copies(key)
    assert dropped == []
    monkeypatch.setenv("PHOTO_CDN_DISTRIBUTION_ID", "ZZDIST")
    await pl.forget_edge_copies(key)
    assert dropped == [("ZZDIST", [key])]


# ── the introduction ────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("given,stored", [
    (None, None), ("", None), ("  \n\t ", None), ("\u200b\u200d \u00a0", None),
    ("  Small groups,\r\n\n slow   roads. ", "Small groups, slow roads."),
    ("<b>x</b> & https://fernhollow.example.com", "<b>x</b> & https://fernhollow.example.com"),
    ("Đi chậm \U0001f468\u200d\U0001f33e", "Đi chậm \U0001f468\u200d\U0001f33e"),
    ("x" * 50, "x" * 50),
])
def test_the_introduction_is_one_paragraph_of_plain_text(given, stored):
    assert tp.clean_intro(given, 50) == stored


@pytest.mark.parametrize("given,code", [
    ("x" * 51, tp.INTRO_TOO_LONG), ("a\x00b", tp.INTRO_INVALID), ("a\x1cb", tp.INTRO_INVALID),
    ("a\x85b", tp.INTRO_INVALID), ("abc\u202edef", tp.INTRO_INVALID), ("abc\u2067def", tp.INTRO_INVALID),
    ("a\ud800b", tp.INTRO_INVALID), (5, tp.INTRO_INVALID),
])
def test_the_introduction_refuses(given, code):
    with pytest.raises(tp.LeadRouteError) as e:
        tp.clean_intro(given, 50)
    assert (e.value.status, e.value.code, e.value.field) == (422, code, "intro_text")
