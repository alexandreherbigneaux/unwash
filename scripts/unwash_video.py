"""Video path of unwash: read the colour tags with ffprobe, name the cause,
write a fixed copy with ffmpeg.

Delivery target is always the one every player and platform agrees on:
Rec.709, limited range, SDR, fully tagged.
"""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

import unwash_colour as colour
from unwash_image import UNPROFILED, compare_dims, match_reference

EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv"}
HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
P3_PRIMARIES = {"smpte432", "smpte431"}
SD_FAMILY = {"smpte170m", "bt470bg"}
STANDARD_TAGS = {"bt709", "iec61966-2-1"} | SD_FAMILY
TAG_CODES = {"bt709": 1, "smpte170m": 6}  # H.264 / HEVC VUI code points
TARGET = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
          "-color_range", "tv"]
# swscale's default rounding shifts colours by a few levels: always ask for the exact path.
EXACT = "flags=lanczos+accurate_rnd+full_chroma_int"
TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
           "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv")


def run(cmd, **kwargs):
    if shutil.which(cmd[0]) is None:
        raise ValueError("ffmpeg and ffprobe are required for video (https://ffmpeg.org)")
    done = subprocess.run(cmd, capture_output=True, **kwargs)
    if done.returncode != 0:
        tail = done.stderr.decode(errors="replace").strip().splitlines()[-1:]
        raise ValueError(f"{cmd[0]} failed: {' '.join(tail) or 'unknown error'}")
    return done.stdout


# ---------- facts ----------

def probe(path):
    out = json.loads(run([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=codec_name,pix_fmt,width,height,color_range,color_space,"
        "color_transfer,color_primaries", "-of", "json", str(path)]))
    if not out.get("streams"):
        raise ValueError("no video stream found")
    s = out["streams"][0]
    depth = re.search(r"p(\d\d)", s.get("pix_fmt", ""))
    return {"codec": s.get("codec_name", "unknown"), "pix_fmt": s.get("pix_fmt", "unknown"),
            "width": s["width"], "height": s["height"],
            "bit_depth": int(depth.group(1)) if depth else 8,
            "range": s.get("color_range", "unknown"),
            "primaries": s.get("color_primaries", "unknown"),
            "transfer": s.get("color_transfer", "unknown"),
            "matrix": s.get("color_space", "unknown")}


def luma_extent(path, bit_depth):
    """Luma span of a sample of frames on an 8-bit scale, ignoring the extreme 0.5 %
    at each end (compression ringing overshoots the real range)."""
    raw = run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-vf",
               "select='not(mod(n\\,10))',setpts=N/FRAME_RATE/TB,extractplanes=y",
               "-frames:v", "12", "-f", "rawvideo", "-"])
    luma = np.frombuffer(raw, dtype=np.uint8 if bit_depth == 8 else "<u2")
    if luma.size == 0:
        return None
    low, high = np.percentile(luma[::7], [0.5, 99.5]) / 2 ** (bit_depth - 8)
    return [int(round(low)), int(round(high))]


def matrix_family(info):
    """The YCbCr matrix of the file: Rec.601 only when tagged so, Rec.709 otherwise."""
    return "smpte170m" if info["matrix"] in SD_FAMILY else "bt709"


def flagged_range(info):
    return "full" if info["range"] == "pc" else "limited"


def diagnose(info):
    tags = [info["primaries"], info["transfer"], info["matrix"]]
    known = [t for t in tags if t != "unknown"]
    if not info["pix_fmt"].startswith("yuv") or info["pix_fmt"].startswith("yuva"):
        return "unsupported", f"pixel format {info['pix_fmt']} (YCbCr without transparency only)"
    if info["transfer"] in HDR_TRANSFERS:
        return "hdr", ("HDR video: washed out and grey wherever it is shown without HDR "
                       "support or tone mapping.")
    if info["primaries"] in P3_PRIMARIES:
        return "wide-gamut", ("Tagged P3: right in colour-managed players, washed out "
                              "wherever the tags are ignored.")
    if any(t not in STANDARD_TAGS for t in known):
        return "unsupported", f"colour tags {'/'.join(tags)} are not Rec.709, Rec.601, P3 or HDR"
    if len(known) < 3:
        return "unlabelled", ("Colour tags are missing: each player guesses, and the guesses "
                              "differ. If the pixels are really P3, that is the washed-out look.")
    if info["range"] == "pc":
        return "full-range", ("Tagged full range: players that assume limited range show it "
                              "with the wrong contrast.")
    return "standard", ("Fully tagged Rec.709, limited range: the file is right. A washed-out "
                        "look comes from the viewer, see references/causes.md.")


def range_hint(info, extent):
    if extent is None:
        return None
    low, high = extent
    if flagged_range(info) == "full" and low >= 15 and high <= 236:
        return ("luma stays inside 16-235 although the file is flagged full range: it may be "
                "limited-range video with a wrong flag, which shows grey blacks")
    if flagged_range(info) == "limited" and (low < 10 or high > 242):
        return ("luma goes well outside 16-235 although the file is read as limited range: "
                "it may be full-range video, which shows crushed blacks")
    return None


NEXT = {
    "hdr": "fix (tone-maps to SDR Rec.709, re-encodes)",
    "wide-gamut": "fix (converts to Rec.709, re-encodes)",
    "full-range": "fix (converts to limited range, re-encodes)",
    "unlabelled": "fix --reference <capture of the design> --at <seconds>, or fix --assume "
                  "standard (adds the tags, lossless) or --assume p3 (converts, re-encodes)",
}


def inspect(path):
    """Facts and diagnosis for one video. Writes nothing."""
    info = probe(path)
    diagnosis, detail = diagnose(info)
    report = {"file": str(path), "kind": "video", "codec": info["codec"],
              "size": [info["width"], info["height"]], "pix_fmt": info["pix_fmt"],
              "tags": {k: info[k] for k in ("primaries", "transfer", "matrix", "range")},
              "diagnosis": diagnosis, "detail": detail}
    if diagnosis != "unsupported":
        report["luma_extent"] = luma_extent(path, info["bit_depth"])
        hint = range_hint(info, report["luma_extent"])
        if hint:
            report["range_hint"] = hint
    if diagnosis in NEXT:
        report["next"] = NEXT[diagnosis]
    return report


# ---------- reference ----------

def frame(path, info, pixel_range, at, size=256):
    """One frame as RGB 8-bit, decoded with an explicit matrix and range."""
    w, h = compare_dims(info["width"], info["height"], size)
    raw = run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-map", "0:v:0",
               "-frames:v", "1", "-vf",
               f"scale={w}:{h}:{EXACT}:in_color_matrix={matrix_family(info)}:"
               f"in_range={'pc' if pixel_range == 'full' else 'tv'}:out_range=pc,format=rgb24",
               "-f", "rawvideo", "-"])
    if len(raw) != w * h * 3:
        raise ValueError(f"no frame at {at}s")
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3)


def reference_check(path, info, reference_path, at):
    """Which reading of the frame at `at` seconds matches the reference?

    Gamut (Rec.709 or P3) and range (limited or full) are judged separately,
    so a grey image can still settle the range and a flat one the gamut.
    """
    limited, full = frame(path, info, "limited", at), frame(path, info, "full", at)
    readings = {"rec709-limited": limited, "rec709-full": full,
                "p3-limited": colour.p3_to_srgb8(limited), "p3-full": colour.p3_to_srgb8(full)}
    result = match_reference(reference_path, info["width"], info["height"],
                             lambda ref8: colour.closest_reading(readings, ref8))
    d = result["distances"]

    def axis(a, b):
        best_a = min(v for k, v in d.items() if a in k)
        best_b = min(v for k, v in d.items() if b in k)
        if abs(best_a - best_b) < colour.INCONCLUSIVE_DELTA_E:
            return "inconclusive"
        return a if best_a < best_b else b

    out = {"distances": d, "at_seconds": at, "reference_trimmed": result["reference_trimmed"],
           "gamut": axis("rec709", "p3"), "range": axis("limited", "full")}
    if out["gamut"] == "rec709" and not result["reference_profiled"]:
        out.update(gamut="inconclusive", note=UNPROFILED)
    return out


# ---------- fix ----------

def label(path, dest, info):
    """Add Rec.709 (or Rec.601 for SD) tags, limited range, without re-encoding."""
    family = matrix_family(info)
    code = TAG_CODES[family]
    vui = (f"colour_primaries={code}:transfer_characteristics={code}:"
           f"matrix_coefficients={code}:video_full_range_flag=0")
    bsf = {"h264": f"h264_metadata={vui}", "hevc": f"hevc_metadata={vui}",
           "prores": f"prores_metadata=color_primaries={family}:color_trc={family}:"
                     f"colorspace={family}"}[info["codec"]]
    run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-map", "0", "-c", "copy",
         "-bsf:v", bsf, "-color_primaries", family, "-color_trc", family,
         "-colorspace", family, "-color_range", "tv", str(dest)])


def convert(path, dest, info, gamut, pixel_range, hdr=False):
    """Re-encode to Rec.709 limited SDR, reading the pixels as gamut / pixel_range."""
    prores = info["codec"] == "prores"
    out_fmt = "yuv422p10le" if prores else "yuv420p"
    encoder = (["-c:v", "prores_ks", "-profile:v", "3"] if prores
               else ["-c:v", "libx264", "-crf", "16", "-preset", "slow"])
    with tempfile.TemporaryDirectory() as tmp:
        if hdr:
            if b" zscale " not in run(["ffmpeg", "-hide_banner", "-filters"]):
                raise ValueError("this ffmpeg build has no zscale filter (libzimg), "
                                 "needed to tone-map HDR")
            chain = [TONEMAP, f"format={out_fmt}"]
        else:
            chain = [f"scale={EXACT}:in_color_matrix={matrix_family(info)}:"
                     f"in_range={'pc' if pixel_range == 'full' else 'tv'}:out_range=pc",
                     "format=gbrp16le"]
            if gamut == "p3":
                colour.write_p3_cube(Path(tmp) / "p3.cube")
                chain.append("lut3d=file=p3.cube:interp=tetrahedral")
            chain += [f"scale={EXACT}:out_color_matrix=bt709:out_range=tv", f"format={out_fmt}"]
        faststart = ["-movflags", "+faststart"] if dest.suffix.lower() != ".mkv" else []
        run(["ffmpeg", "-v", "error", "-y", "-i", str(Path(path).resolve()),
             "-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0",
             "-vf", ",".join(chain), *encoder, "-pix_fmt", out_fmt, "-c:a", "copy",
             *TARGET, *faststart, str(Path(dest).resolve())], cwd=tmp)


def fix(path, mode="srgb", assume=None, pixel_range=None, reference=None, at=0.0,
        overwrite=False):
    """Write a fixed copy next to the video. Never guesses an unlabelled file."""
    report = inspect(path)
    diagnosis = report["diagnosis"]
    info = probe(path)
    if diagnosis == "unsupported":
        report["status"] = f"skipped: {report['detail']}"
        return report
    if mode == "tag":
        report["status"] = ("skipped: --mode tag is for images. Video is always delivered "
                            "as Rec.709")
        return report

    # What the pixels really are. Tags are the default. A measurement can override
    # them; the user's word only fills in a missing gamut or corrects the range flag.
    gamut = {"wide-gamut": "p3", "unlabelled": None}.get(diagnosis, "rec709")
    actual_range = flagged_range(info)
    if diagnosis != "hdr":
        if reference is not None:
            check = report["reference"] = reference_check(path, info, reference, at)
            if check["gamut"] != "inconclusive":
                gamut = check["gamut"]
            if check["range"] != "inconclusive":
                actual_range = check["range"]
        if assume is not None:
            if diagnosis == "unlabelled" and gamut is None:
                gamut = {"p3": "p3", "standard": "rec709"}[assume]
            else:
                report["note"] = "--assume ignored: it only applies to unlabelled files"
        actual_range = pixel_range or actual_range
        if gamut is None:
            report["status"] = ("needs-evidence: colour tags are missing, so Rec.709 and P3 "
                                "are both possible"
                                + (" and the reference does not tell them apart"
                                   if reference is not None else "")
                                + ". Pass --reference or --assume")
            return report

    needs_convert = diagnosis == "hdr" or gamut == "p3" or actual_range == "full"
    if not needs_convert and diagnosis == "standard":
        report["status"] = ("skipped: the file is right as tagged. The washed-out look "
                            "comes from the viewer")
        return report

    dest = path.with_name(f"{path.stem}-rec709{path.suffix}")
    if dest.exists() and not overwrite:
        report["status"] = f"skipped: {dest.name} already exists (use --overwrite)"
        return report
    if gamut == "p3" and diagnosis != "hdr":
        report["clipped_pixels"] = round(
            colour.clipped_share(frame(path, info, actual_range, at)), 4)

    if needs_convert or info["codec"] not in ("h264", "hevc", "prores"):
        convert(path, dest, info, gamut, actual_range, hdr=diagnosis == "hdr")
        report["action"] = ("tone-mapped to SDR Rec.709, re-encoded" if diagnosis == "hdr"
                            else f"read as {gamut} {actual_range} range, "
                                 "re-encoded to Rec.709 limited")
    else:
        label(path, dest, info)
        report["action"] = "tagged, video stream untouched"

    check = probe(dest)
    report.update(
        output=str(dest),
        output_tags={k: check[k] for k in ("primaries", "transfer", "matrix", "range")},
        same_size=[check["width"], check["height"]] == report["size"],
        verified=diagnose(check)[0] == "standard",
        status="fixed",
    )
    return report
