import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import unwash  # noqa: E402

SRGB_ICC = (ROOT / "profiles" / "sRGB-v2-magic.icc").read_bytes()
P3_ICC = (ROOT / "profiles" / "DisplayP3Compat-v2-magic.icc").read_bytes()
ORANGE = (200, 100, 50)            # inside sRGB once converted
ORANGE_FIXED = (215, 93, 31)       # the same colour expressed in sRGB
P3_RED = (255, 0, 0)               # outside sRGB, gets clipped


def solid(path, colour, mode="RGB", icc=None, size=(64, 32)):
    img = Image.new(mode, size, colour)
    img.save(path, **({"icc_profile": icc} if icc else {}))
    return path


def pixel(path):
    return Image.open(path).getpixel((5, 5))


def test_untagged_export_is_converted_to_srgb(tmp_path):
    r = unwash.process(solid(tmp_path / "a.png", ORANGE), "srgb", "-srgb")
    assert r["status"] == "fixed"
    assert r["output_profile"] == "sRGB"
    assert pixel(r["output"]) == ORANGE_FIXED


def test_transparency_and_size_are_kept(tmp_path):
    r = unwash.process(solid(tmp_path / "a.png", ORANGE + (128,), "RGBA"), "srgb", "-srgb")
    assert r["same_size"] and r["alpha_kept"]
    assert pixel(r["output"])[3] == 128


def test_original_is_untouched(tmp_path):
    src = solid(tmp_path / "a.png", ORANGE)
    before = src.read_bytes()
    unwash.process(src, "srgb", "-srgb")
    assert src.read_bytes() == before


def test_srgb_file_is_skipped(tmp_path):
    r = unwash.process(solid(tmp_path / "a.png", ORANGE, icc=SRGB_ICC), "srgb", "-srgb")
    assert r["status"] == "skipped: already sRGB"


def test_existing_output_is_not_overwritten(tmp_path):
    src = solid(tmp_path / "a.png", ORANGE)
    unwash.process(src, "srgb", "-srgb")
    assert unwash.process(src, "srgb", "-srgb")["status"].startswith("skipped: a-srgb.png already exists")
    assert unwash.process(src, "srgb", "-srgb", overwrite=True)["status"] == "fixed"


def test_tag_mode_keeps_pixels_and_embeds_p3(tmp_path):
    r = unwash.process(solid(tmp_path / "a.png", ORANGE), "tag", "-p3")
    assert pixel(r["output"]) == ORANGE
    assert "P3" in r["output_profile"]


def test_p3_tagged_file_is_converted_from_its_own_profile(tmp_path):
    r = unwash.process(solid(tmp_path / "a.png", ORANGE, icc=P3_ICC), "srgb", "-srgb")
    assert r["status"] == "fixed"
    assert max(abs(a - b) for a, b in zip(pixel(r["output"]), ORANGE_FIXED)) <= 1


def test_clipped_share_is_reported(tmp_path):
    inside = unwash.process(solid(tmp_path / "in.png", ORANGE), "srgb", "-srgb")
    outside = unwash.process(solid(tmp_path / "out.png", P3_RED), "srgb", "-srgb")
    assert inside["clipped_pixels"] == 0
    assert outside["clipped_pixels"] == 1


def test_reference_confirms_p3_export(tmp_path):
    # The design looked like ORANGE_FIXED in sRGB; the export holds raw P3 values.
    export = solid(tmp_path / "export.png", ORANGE)
    reference = solid(tmp_path / "design.png", ORANGE_FIXED, icc=SRGB_ICC)
    r = unwash.process(export, "srgb", "-srgb", reference=reference)
    assert r["reference"]["verdict"] == "p3"
    assert r["status"] == "fixed"


def test_reference_stops_conversion_of_a_correct_export(tmp_path):
    export = solid(tmp_path / "export.png", ORANGE)
    reference = solid(tmp_path / "design.png", ORANGE, icc=SRGB_ICC)
    r = unwash.process(export, "srgb", "-srgb", reference=reference)
    assert r["reference"]["verdict"] == "srgb"
    assert r["status"] == "skipped: export already matches the reference as sRGB"
    assert not (tmp_path / "export-srgb.png").exists()


def test_reference_with_other_framing_is_refused(tmp_path, capsys):
    export = solid(tmp_path / "export.png", ORANGE, size=(64, 32))
    reference = solid(tmp_path / "design.png", ORANGE, size=(32, 32))
    unwash.main([str(export), "--reference", str(reference)])
    out = json.loads(capsys.readouterr().out)
    assert out["files"][0]["status"].startswith("error: the reference must show the same framing")


def test_greyscale_is_skipped(tmp_path):
    r = unwash.process(solid(tmp_path / "g.png", 128, "L"), "srgb", "-srgb")
    assert r["status"].startswith("skipped: mode L")
