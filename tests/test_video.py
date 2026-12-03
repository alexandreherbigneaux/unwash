import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import unwash_video as video  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

ORANGE = (200, 100, 50)
ORANGE_FIXED = (215, 93, 31)   # ORANGE read as Display P3, expressed in sRGB
RAMP = "ramp"                  # black-to-white gradient, to exercise the range


def clip(path, colour=ORANGE, pixel_range="tv", tags=None, codec="libx264", extra=()):
    """A one-second clip whose pixels hold `colour`, encoded Rec.709 in `pixel_range`."""
    still = path.with_suffix(".src.png")
    if colour == RAMP:
        Image.fromarray(np.tile(np.linspace(0, 255, 320, dtype=np.uint8), (180, 1))).convert("RGB").save(still)
    else:
        Image.new("RGB", (320, 180), colour).save(still)
    fmt = {"libx264": "yuv420p", "libx265": "yuv420p", "prores_ks": "yuv422p10le"}[codec]
    quality = ["-crf", "4"] if codec != "prores_ks" else []
    quiet = ["-x265-params", "log-level=error"] if codec == "libx265" else []
    cmd = ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(still), "-t", "1", "-r", "25",
           "-vf", f"scale=flags=accurate_rnd+full_chroma_int:in_range=pc:out_color_matrix=bt709:"
           f"out_range={pixel_range},format={fmt}",
           "-c:v", codec, *quality, *quiet]
    for key, value in (tags or {}).items():
        cmd += [f"-{key}", value]
    subprocess.run([*cmd, *extra, str(path)], check=True)
    still.unlink()
    return path


BT709 = {"color_primaries": "bt709", "color_trc": "bt709", "colorspace": "bt709", "color_range": "tv"}


def shown(path, at=0.0):
    """The centre pixel as a standard player shows it."""
    info = video.probe(path)
    return tuple(int(v) for v in video.frame(path, info, video.flagged_range(info), at)[70, 100])


def close(a, b, tolerance=3):
    return max(abs(x - y) for x, y in zip(a, b)) <= tolerance


# ---------- inspect ----------

def test_inspect_names_the_causes_and_writes_nothing(tmp_path):
    cases = {
        "unlabelled": clip(tmp_path / "a.mp4"),
        "standard": clip(tmp_path / "b.mp4", tags=BT709),
        "full-range": clip(tmp_path / "c.mp4", pixel_range="pc", tags={**BT709, "color_range": "pc"}),
        "wide-gamut": clip(tmp_path / "d.mp4", tags={**BT709, "color_primaries": "smpte432"}),
    }
    for expected, path in cases.items():
        assert video.inspect(path)["diagnosis"] == expected
    assert len(list(tmp_path.iterdir())) == 4


def test_range_hint_flags_limited_pixels_under_a_full_range_flag(tmp_path):
    path = clip(tmp_path / "a.mp4", RAMP, pixel_range="tv", tags={**BT709, "color_range": "pc"})
    assert "wrong flag" in video.inspect(path)["range_hint"]


def test_range_hint_flags_full_range_pixels_read_as_limited(tmp_path):
    path = clip(tmp_path / "a.mp4", RAMP, pixel_range="pc", tags=BT709)
    assert "full-range video" in video.inspect(path)["range_hint"]
    assert "range_hint" not in video.inspect(clip(tmp_path / "b.mp4", RAMP, tags=BT709))


# ---------- the evidence gate ----------

def test_unlabelled_video_is_not_guessed(tmp_path):
    r = video.fix(clip(tmp_path / "a.mp4"))
    assert r["status"].startswith("needs-evidence")
    assert not (tmp_path / "a-rec709.mp4").exists()


def test_standard_file_is_left_alone(tmp_path):
    r = video.fix(clip(tmp_path / "a.mp4", tags=BT709))
    assert r["status"].startswith("skipped: the file is right as tagged")


# ---------- fix ----------

@pytest.mark.parametrize("codec,ext", [("libx264", ".mp4"), ("libx265", ".mp4"), ("prores_ks", ".mov")])
def test_assume_standard_adds_tags_without_touching_the_stream(tmp_path, codec, ext):
    src = clip(tmp_path / f"a{ext}", codec=codec)
    r = video.fix(src, assume="standard")
    assert r["status"] == "fixed" and r["verified"]
    assert r["action"] == "tagged, video stream untouched"
    tags = r["output_tags"]
    assert (tags["primaries"], tags["transfer"], tags["matrix"]) == ("bt709",) * 3
    assert tags["range"] == ("unknown" if codec == "prores_ks" else "tv")  # ProRes has no range flag

    def frames_md5(path):
        return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "md5", "-"],
                              capture_output=True, check=True).stdout
    assert frames_md5(src) == frames_md5(r["output"])


def test_assume_p3_converts_like_the_image_path(tmp_path):
    r = video.fix(clip(tmp_path / "a.mp4"), assume="p3")
    assert r["status"] == "fixed" and r["verified"]
    assert r["clipped_pixels"] == 0
    assert close(shown(Path(r["output"])), ORANGE_FIXED)


def test_the_users_word_does_not_override_existing_tags(tmp_path):
    r = video.fix(clip(tmp_path / "a.mp4", tags=BT709), assume="p3")
    assert r["status"].startswith("skipped: the file is right as tagged")
    assert "--assume ignored" in r["note"]


def test_a_measurement_does_override_wrong_tags(tmp_path):
    src = clip(tmp_path / "a.mp4", tags=BT709)  # P3 pixels under Rec.709 tags
    r = video.fix(src, reference=reference(tmp_path / "design.png", ORANGE_FIXED))
    assert r["reference"]["gamut"] == "p3"
    assert close(shown(Path(r["output"])), ORANGE_FIXED)


def test_range_alone_is_not_enough_for_an_unlabelled_file(tmp_path):
    assert video.fix(clip(tmp_path / "a.mp4"), pixel_range="full")["status"].startswith("needs-evidence")


def test_out_of_gamut_colours_are_clipped_and_counted(tmp_path):
    r = video.fix(clip(tmp_path / "a.mp4", (255, 0, 0)), assume="p3")
    assert r["clipped_pixels"] == 1
    assert close(shown(Path(r["output"])), (255, 0, 0), tolerance=4)


def test_full_range_is_converted_to_limited(tmp_path):
    src = clip(tmp_path / "a.mp4", pixel_range="pc", tags={**BT709, "color_range": "pc"})
    r = video.fix(src)
    assert r["output_tags"]["range"] == "tv" and r["verified"]
    assert close(shown(Path(r["output"])), ORANGE)


def test_wrong_full_range_flag_is_corrected_without_reencoding(tmp_path):
    src = clip(tmp_path / "a.mp4", pixel_range="tv", tags={**BT709, "color_range": "pc"})
    r = video.fix(src, pixel_range="limited")
    assert r["action"] == "tagged, video stream untouched"
    assert close(shown(Path(r["output"])), ORANGE)


def test_hdr_is_tone_mapped_to_sdr(tmp_path):
    src = clip(tmp_path / "a.mp4", (119, 119, 119), codec="libx265", extra=["-pix_fmt", "yuv420p10le"],
               tags={"color_primaries": "bt2020", "color_trc": "arib-std-b67", "colorspace": "bt2020nc"})
    assert video.inspect(src)["diagnosis"] == "hdr"
    r = video.fix(src)
    assert r["status"] == "fixed" and r["verified"]
    assert r["output_tags"]["transfer"] == "bt709"


def test_prores_stays_prores(tmp_path):
    r = video.fix(clip(tmp_path / "a.mov", codec="prores_ks"), assume="p3")
    out = video.probe(r["output"])
    assert out["codec"] == "prores" and r["verified"]
    assert close(shown(Path(r["output"])), ORANGE_FIXED)


def test_original_is_untouched_and_output_not_overwritten(tmp_path):
    src = clip(tmp_path / "a.mp4")
    before = src.read_bytes()
    video.fix(src, assume="standard")
    assert src.read_bytes() == before
    assert video.fix(src, assume="standard")["status"].startswith("skipped: a-rec709.mp4 already exists")


# ---------- reference ----------

SRGB_ICC = (ROOT / "profiles" / "sRGB-v2-magic.icc").read_bytes()


def reference(path, colour, profiled=True):
    """A capture of the design. Mac screenshots carry a profile, Windows ones do not."""
    Image.new("RGB", (320, 180), colour).save(path, **({"icc_profile": SRGB_ICC} if profiled else {}))
    return path


def test_reference_detects_p3_pixels(tmp_path):
    r = video.fix(clip(tmp_path / "a.mp4"), reference=reference(tmp_path / "design.png", ORANGE_FIXED))
    assert r["reference"]["gamut"] == "p3"
    assert close(shown(Path(r["output"])), ORANGE_FIXED)


def test_reference_detects_full_range_pixels_read_as_limited(tmp_path):
    src = clip(tmp_path / "a.mp4", pixel_range="pc", tags=BT709)
    r = video.fix(src, reference=reference(tmp_path / "design.png", ORANGE))
    assert r["reference"]["range"] == "full"
    assert close(shown(Path(r["output"])), ORANGE)


def test_reference_that_agrees_with_the_tags_changes_nothing(tmp_path):
    src = clip(tmp_path / "a.mp4", tags=BT709)
    r = video.fix(src, reference=reference(tmp_path / "design.png", ORANGE))
    assert r["status"].startswith("skipped: the file is right as tagged")
    assert r["reference"]["gamut"] == "rec709" and r["reference"]["range"] == "limited"


def test_unprofiled_reference_with_equal_numbers_proves_nothing_about_gamut(tmp_path):
    src = clip(tmp_path / "a.mp4")
    shot = reference(tmp_path / "design.png", ORANGE, profiled=False)
    r = video.fix(src, reference=shot)
    assert r["reference"]["gamut"] == "inconclusive" and r["status"].startswith("needs-evidence")
    assert close(shown(Path(video.fix(src, reference=shot, assume="p3")["output"])), ORANGE_FIXED)
