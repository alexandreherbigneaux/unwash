import json
import struct
import sys
import zlib
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import unwash  # noqa: E402
import unwash_image as image  # noqa: E402

SRGB_ICC = (ROOT / "profiles" / "sRGB-v2-magic.icc").read_bytes()
P3_ICC = (ROOT / "profiles" / "DisplayP3Compat-v2-magic.icc").read_bytes()
ORANGE = (200, 100, 50)            # inside sRGB once converted
ORANGE_FIXED = (215, 93, 31)       # the same colour expressed in sRGB
P3_RED = (255, 0, 0)               # outside sRGB, gets clipped


def solid(path, colour, mode="RGB", icc=None, size=(64, 32), **save):
    img = Image.new(mode, size, colour)
    img.save(path, **({"icc_profile": icc} if icc else {}), **save)
    return path


def add_png_chunk(path, ctype, data):
    raw = path.read_bytes()
    at = raw.index(b"IDAT") - 4
    chunk = struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data))
    path.write_bytes(raw[:at] + chunk + raw[at:])
    return path


def pixel(path):
    return Image.open(path).getpixel((5, 5))


# ---------- inspect ----------

def test_inspect_names_the_three_cases_and_writes_nothing(tmp_path):
    cases = {"unlabelled": solid(tmp_path / "a.png", ORANGE),
             "standard": solid(tmp_path / "b.png", ORANGE, icc=SRGB_ICC),
             "wide-gamut": solid(tmp_path / "c.png", ORANGE, icc=P3_ICC)}
    for expected, path in cases.items():
        assert image.inspect(path)["diagnosis"] == expected
    assert len(list(tmp_path.iterdir())) == 3


def test_png_srgb_chunk_counts_as_an_srgb_label(tmp_path):
    path = add_png_chunk(solid(tmp_path / "a.png", ORANGE), b"sRGB", b"\x00")
    assert image.inspect(path)["diagnosis"] == "standard"
    assert image.fix(path, assume="p3")["status"] == "skipped: already sRGB"


def test_png_cicp_chunk_is_read(tmp_path):
    srgb = add_png_chunk(solid(tmp_path / "s.png", ORANGE), b"cICP", bytes([1, 13, 0, 1]))
    p3 = add_png_chunk(solid(tmp_path / "p.png", ORANGE), b"cICP", bytes([12, 13, 0, 1]))
    assert image.inspect(srgb)["diagnosis"] == "standard"
    assert image.inspect(p3)["diagnosis"] == "wide-gamut"
    assert pixel(image.fix(p3)["output"]) == ORANGE_FIXED


def test_profile_is_classified_by_behaviour_not_by_name(tmp_path):
    assert image.profile_kind(SRGB_ICC)[0] == "srgb"
    assert image.profile_kind(P3_ICC)[0] == "p3"
    assert image.profile_kind((ROOT / "profiles" / "DisplayP3-v4.icc").read_bytes())[0] == "p3"


def test_exif_colorspace_srgb_counts_as_a_label(tmp_path):
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0xA001] = 1
    path = solid(tmp_path / "a.jpg", ORANGE, exif=exif)
    assert image.inspect(path)["label_source"] == "EXIF ColorSpace"


# ---------- the evidence gate ----------

def test_unlabelled_file_is_not_guessed(tmp_path):
    r = image.fix(solid(tmp_path / "a.png", ORANGE))
    assert r["status"].startswith("needs-evidence")
    assert not (tmp_path / "a-srgb.png").exists()


def test_assume_p3_converts_to_srgb(tmp_path):
    r = image.fix(solid(tmp_path / "a.png", ORANGE), assume="p3")
    assert r["status"] == "fixed" and r["verified"]
    assert r["action"] == "converted to sRGB"
    assert pixel(r["output"]) == ORANGE_FIXED


def test_assume_standard_only_adds_the_label(tmp_path):
    r = image.fix(solid(tmp_path / "a.png", ORANGE), assume="standard")
    assert r["action"] == "labelled, pixels untouched" and r["verified"]
    assert pixel(r["output"]) == ORANGE


def test_labelling_a_jpeg_does_not_reencode_it(tmp_path):
    src = tmp_path / "a.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.effect_noise((64, 64), 60).convert("RGB").save(src, quality=70, exif=exif)
    for mode, name in (("srgb", "a-srgb.jpg"), ("tag", "a-p3.jpg")):
        r = image.fix(src, mode=mode, assume="standard" if mode == "srgb" else "p3")
        assert Path(r["output"]).name == name and r["verified"]
        assert Image.open(r["output"]).tobytes() == Image.open(src).tobytes()
        assert Image.open(r["output"]).getexif()[0x0112] == 6


def test_reference_confirms_p3_export(tmp_path):
    # The design looked like ORANGE_FIXED in sRGB; the export holds raw P3 values.
    export = solid(tmp_path / "export.png", ORANGE)
    reference = solid(tmp_path / "design.png", ORANGE_FIXED, icc=SRGB_ICC)
    r = image.fix(export, reference=reference)
    assert r["reference"]["verdict"] == "p3"
    assert pixel(r["output"]) == ORANGE_FIXED


def test_reference_keeps_the_pixels_of_a_correct_export(tmp_path):
    export = solid(tmp_path / "export.png", ORANGE)
    reference = solid(tmp_path / "design.png", ORANGE, icc=SRGB_ICC)
    r = image.fix(export, reference=reference)
    assert r["reference"]["verdict"] == "srgb"
    assert pixel(r["output"]) == ORANGE


def test_unprofiled_reference_with_equal_numbers_proves_nothing(tmp_path):
    # A Windows screenshot of a P3 canvas: same numbers as the export, no profile.
    export = solid(tmp_path / "export.png", ORANGE)
    shot = solid(tmp_path / "shot.png", ORANGE)
    r = image.fix(export, reference=shot)
    assert r["reference"]["verdict"] == "inconclusive" and r["status"].startswith("needs-evidence")
    r = image.fix(export, reference=shot, assume="p3")
    assert r["status"] == "fixed" and pixel(r["output"]) == ORANGE_FIXED


def test_reference_with_other_framing_is_refused(tmp_path, capsys):
    export = solid(tmp_path / "export.png", ORANGE, size=(64, 32))
    reference = solid(tmp_path / "design.png", ORANGE, size=(32, 32))
    unwash.main(["fix", str(export), "--reference", str(reference)])
    out = json.loads(capsys.readouterr().out)
    assert out["files"][0]["status"].startswith("error: the reference must show the same framing")


def test_screenshot_border_around_the_design_is_trimmed(tmp_path):
    export = solid(tmp_path / "export.png", ORANGE, size=(64, 32))
    shot = Image.new("RGB", (84, 52), (20, 20, 20))       # dark app chrome around the design
    shot.paste(Image.new("RGB", (64, 32), ORANGE_FIXED), (12, 6))
    shot.save(tmp_path / "shot.png")
    r = image.fix(export, reference=tmp_path / "shot.png")
    assert r["reference"]["verdict"] == "p3" and r["reference"]["reference_trimmed"]


def test_reference_showing_another_picture_is_refused(tmp_path, capsys):
    export = solid(tmp_path / "export.png", ORANGE)
    reference = solid(tmp_path / "design.png", (20, 60, 200))
    unwash.main(["fix", str(export), "--reference", str(reference)])
    out = json.loads(capsys.readouterr().out)
    assert out["files"][0]["status"].startswith("error: the reference does not show the same picture")
    assert not (tmp_path / "export-srgb.png").exists()


# ---------- fix ----------

def test_p3_labelled_file_is_converted_from_its_own_profile(tmp_path):
    r = image.fix(solid(tmp_path / "a.png", ORANGE, icc=P3_ICC))
    assert r["status"] == "fixed"
    assert max(abs(a - b) for a, b in zip(pixel(r["output"]), ORANGE_FIXED)) <= 1


def test_tag_mode_keeps_pixels_and_embeds_p3(tmp_path):
    r = image.fix(solid(tmp_path / "a.png", ORANGE), mode="tag", assume="p3")
    assert Path(r["output"]).name == "a-p3.png" and r["verified"]
    assert pixel(r["output"]) == ORANGE
    assert "P3" in r["output_label"]


def test_transparency_and_size_are_kept(tmp_path):
    r = image.fix(solid(tmp_path / "a.png", ORANGE + (128,), "RGBA"), assume="p3")
    assert r["same_size"] and r["alpha_kept"]
    assert pixel(r["output"])[3] == 128


def test_original_is_untouched(tmp_path):
    src = solid(tmp_path / "a.png", ORANGE)
    before = src.read_bytes()
    image.fix(src, assume="p3")
    assert src.read_bytes() == before


def test_existing_output_is_not_overwritten(tmp_path):
    src = solid(tmp_path / "a.png", ORANGE)
    image.fix(src, assume="p3")
    assert image.fix(src, assume="p3")["status"].startswith("skipped: a-srgb.png already exists")
    assert image.fix(src, assume="p3", overwrite=True)["status"] == "fixed"


def test_clipped_share_is_reported(tmp_path):
    inside = image.fix(solid(tmp_path / "in.png", ORANGE), assume="p3")
    outside = image.fix(solid(tmp_path / "out.png", P3_RED), assume="p3")
    assert inside["clipped_pixels"] == 0
    assert outside["clipped_pixels"] == 1


def test_exif_survives(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation
    r = image.fix(solid(tmp_path / "a.jpg", ORANGE, exif=exif), assume="p3")
    assert Image.open(r["output"]).getexif()[0x0112] == 6


def test_lossless_webp_stays_lossless(tmp_path):
    r = image.fix(solid(tmp_path / "a.webp", ORANGE, lossless=True), assume="p3")
    assert image.webp_is_lossless(r["output"])
    assert pixel(r["output"]) == ORANGE_FIXED


# ---------- honest limits ----------

def test_16_bit_png_is_skipped_not_silently_reduced(tmp_path):
    path = tmp_path / "deep.png"
    row = b"\x00" + struct.pack(">3H", 51400, 25700, 12850) * 4
    body = struct.pack(">2I5B", 4, 4, 16, 2, 0, 0, 0)

    def chunk(ctype, data):
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", body)
                     + chunk(b"IDAT", zlib.compress(row * 4)) + chunk(b"IEND", b""))
    assert image.fix(path, assume="p3")["status"].startswith("skipped: 16-bit PNG")


def test_animated_image_is_skipped(tmp_path):
    frames = [Image.new("RGB", (16, 16), c) for c in (ORANGE, P3_RED)]
    frames[0].save(tmp_path / "a.webp", save_all=True, append_images=frames[1:])
    assert image.fix(tmp_path / "a.webp", assume="p3")["status"].startswith("skipped: animated")


def test_greyscale_is_skipped(tmp_path):
    assert image.fix(solid(tmp_path / "g.png", 128, "L"), assume="p3")["status"].startswith("skipped: mode L")


# ---------- command line ----------

def test_folder_run_skips_its_own_outputs(tmp_path, capsys):
    solid(tmp_path / "a.png", ORANGE)
    unwash.main(["fix", str(tmp_path), "--assume", "p3"])
    capsys.readouterr()
    unwash.main(["fix", str(tmp_path), "--assume", "p3", "--overwrite"])
    out = json.loads(capsys.readouterr().out)
    assert [Path(f["file"]).name for f in out["files"]] == ["a.png"]


def test_unsupported_file_is_reported_not_crashed(tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("hello")
    unwash.main(["inspect", str(tmp_path / "notes.txt")])
    assert "not a supported image or video" in capsys.readouterr().out
