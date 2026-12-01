#!/usr/bin/env python3
"""unwash: fix washed-out exports made on a Display P3 screen.

Design tools often write the P3 pixel values of a wide-gamut screen without
the Display P3 profile that gives them their meaning. Viewers then read those
values as sRGB and the image looks dull.

Modes:
  srgb (default)  Read untagged pixels as Display P3, convert them to sRGB and
                  embed an sRGB profile. Looks right everywhere.
  tag             Keep the pixels and embed a Display P3 profile. Lossless and
                  keeps the wide gamut, but only colour-managed viewers show it.

--reference compares the export with a capture of the original design and
only converts when reading the export as P3 matches it better than reading it
as sRGB. Files that already carry a profile are never guessed. Originals are
never modified.
"""
import argparse
import json
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms

PROFILES = Path(__file__).resolve().parent.parent / "profiles"
P3_SOURCE = PROFILES / "DisplayP3-v4.icc"
P3_EMBED = PROFILES / "DisplayP3Compat-v2-magic.icc"
SRGB = PROFILES / "sRGB-v2-magic.icc"
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}

# Linear Display P3 -> linear sRGB (both D65).
P3_TO_SRGB = np.array([
    [1.2249401, -0.2249404, 0.0],
    [-0.0420569, 1.0420571, 0.0],
    [-0.0196376, -0.0786361, 1.0982735],
])
# Linear sRGB -> XYZ (D65), for Lab comparisons.
SRGB_TO_XYZ = np.array([
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
])
D65 = np.array([0.95047, 1.0, 1.08883])
INCONCLUSIVE_DELTA_E = 1.0  # below this gap, the two readings look the same


# ---------- colour maths ----------

def decode(rgb8):
    """sRGB / Display P3 transfer curve (they share it): 8-bit -> linear."""
    v = rgb8.astype(np.float64) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def encode(lin):
    v = np.clip(lin, 0.0, 1.0)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055) * 255.0


def p3_to_srgb8(rgb8):
    return encode(decode(rgb8) @ P3_TO_SRGB.T)


def to_lab(srgb8):
    xyz = (decode(srgb8) @ SRGB_TO_XYZ.T) / D65
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16,
                     500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], axis=-1)


def gamut_clipped_share(rgb8):
    """Share of pixels whose P3 colour falls outside sRGB and gets clipped."""
    lin = decode(rgb8.reshape(-1, 3)) @ P3_TO_SRGB.T
    outside = np.any((lin < -1e-4) | (lin > 1 + 1e-4), axis=1)
    return float(outside.mean())


# ---------- profiles ----------

def profile_name(icc_bytes):
    if not icc_bytes:
        return None
    try:
        prof = ImageCms.ImageCmsProfile(BytesIO(icc_bytes))
        return ImageCms.getProfileDescription(prof).strip() or "unnamed profile"
    except Exception:
        return "unreadable profile"


def is_srgb(name):
    return name is not None and "srgb" in name.lower()


def is_p3(name):
    return name is not None and "p3" in name.lower()


def as_srgb8(img):
    """Pixels of any RGB image as sRGB 8-bit, honouring its embedded profile."""
    rgb = img.convert("RGB")
    icc = img.info.get("icc_profile")
    if icc and not is_srgb(profile_name(icc)):
        rgb = ImageCms.profileToProfile(
            rgb, ImageCms.ImageCmsProfile(BytesIO(icc)), ImageCms.getOpenProfile(str(SRGB)),
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC, outputMode="RGB")
    return np.asarray(rgb)


# ---------- reference check ----------

def compare_with_reference(export, reference_path, size=256):
    """Mean ΔE (CIE76) between the reference and both readings of the export."""
    ref = Image.open(reference_path)
    ea, ra = export.width / export.height, ref.width / ref.height
    if abs(ea - ra) / ea > 0.02:
        raise ValueError("the reference must show the same framing as the export "
                         f"(aspect {ea:.3f} vs {ra:.3f})")
    scale = min(1.0, size / max(export.size))
    dims = (max(1, round(export.width * scale)), max(1, round(export.height * scale)))
    exp8 = np.asarray(export.convert("RGB").resize(dims, Image.LANCZOS))
    ref8 = np.asarray(Image.fromarray(as_srgb8(ref)).resize(dims, Image.LANCZOS))
    ref_lab = to_lab(ref8)
    as_srgb = float(np.linalg.norm(to_lab(exp8) - ref_lab, axis=-1).mean())
    as_p3 = float(np.linalg.norm(to_lab(p3_to_srgb8(exp8)) - ref_lab, axis=-1).mean())
    if abs(as_srgb - as_p3) < INCONCLUSIVE_DELTA_E:
        verdict = "inconclusive"
    else:
        verdict = "p3" if as_p3 < as_srgb else "srgb"
    return {"delta_e_read_as_srgb": round(as_srgb, 2),
            "delta_e_read_as_p3": round(as_p3, 2),
            "verdict": verdict}


# ---------- processing ----------

def save(img, dest, fmt, icc, src_info):
    kwargs = {"icc_profile": icc}
    if fmt == "JPEG":
        kwargs.update(quality=95, subsampling=0)
    elif fmt == "PNG":
        kwargs.update(optimize=True)
    elif fmt == "WEBP":
        kwargs.update(lossless=bool(src_info.get("lossless")), quality=95)
    img.save(dest, fmt, **kwargs)


def process(path, mode, suffix, overwrite=False, reference=None):
    src = Image.open(path)
    fmt = src.format
    icc_in = src.info.get("icc_profile")
    name = profile_name(icc_in)
    report = {"file": str(path), "source_profile": name or "none", "size": list(src.size)}

    if src.mode not in ("RGB", "RGBA"):
        report["status"] = f"skipped: mode {src.mode} not supported (8-bit RGB/RGBA only)"
        return report
    if is_srgb(name):
        report["status"] = "skipped: already sRGB"
        return report
    if mode == "tag" and name is not None:
        report["status"] = "skipped: already tagged, nothing to add"
        return report

    if reference is not None:
        if name is not None:
            report["status"] = "skipped: has a profile, no guess needed"
            return report
        check = compare_with_reference(src, reference)
        report["reference"] = check
        if check["verdict"] != "p3":
            report["status"] = ("skipped: export already matches the reference as sRGB"
                                if check["verdict"] == "srgb"
                                else "skipped: reference does not tell P3 from sRGB apart")
            return report

    # Gamut loss only applies when the source is Display P3.
    if name is None or is_p3(name):
        report["clipped_pixels"] = round(gamut_clipped_share(np.asarray(src.convert("RGB"))), 4)

    dest = path.with_name(f"{path.stem}{suffix}{path.suffix}")
    if dest.exists() and not overwrite:
        report["status"] = f"skipped: {dest.name} already exists (use --overwrite)"
        return report

    if mode == "tag":
        save(src, dest, fmt, P3_EMBED.read_bytes(), src.info)
    else:
        source = (ImageCms.ImageCmsProfile(BytesIO(icc_in)) if icc_in
                  else ImageCms.getOpenProfile(str(P3_SOURCE)))
        out = ImageCms.profileToProfile(
            src, source, ImageCms.getOpenProfile(str(SRGB)),
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC, outputMode=src.mode)
        save(out, dest, fmt, SRGB.read_bytes(), src.info)

    written = Image.open(dest)
    report.update(
        output=str(dest),
        output_profile=profile_name(written.info.get("icc_profile")),
        same_size=written.size == src.size,
        alpha_kept=(written.mode == "RGBA") == (src.mode == "RGBA"),
        status="fixed",
    )
    return report


def collect(inputs):
    files = []
    for item in map(Path, inputs):
        if item.is_dir():
            files += sorted(p for p in item.iterdir() if p.suffix.lower() in EXTENSIONS)
        elif item.is_file():
            files.append(item)
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="image files or folders")
    ap.add_argument("--mode", choices=["srgb", "tag"], default="srgb")
    ap.add_argument("--reference", help="capture of the original design, for one export")
    ap.add_argument("--suffix", help="output suffix (default -srgb or -p3)")
    ap.add_argument("--zip", help="also bundle the fixed files into this zip")
    ap.add_argument("--overwrite", action="store_true", help="replace existing outputs")
    args = ap.parse_args(argv)
    suffix = args.suffix or ("-srgb" if args.mode == "srgb" else "-p3")

    files = collect(args.inputs)
    if not files:
        sys.exit("No supported images found.")
    if args.reference and len(files) != 1:
        sys.exit("--reference works with exactly one export.")

    reports = []
    for f in files:
        try:
            reports.append(process(f, args.mode, suffix, args.overwrite, args.reference))
        except ValueError as err:
            reports.append({"file": str(f), "status": f"error: {err}"})
    fixed = [r for r in reports if r["status"] == "fixed"]
    if args.zip and fixed:
        with zipfile.ZipFile(args.zip, "w", zipfile.ZIP_DEFLATED) as z:
            for r in fixed:
                z.write(r["output"], Path(r["output"]).name)
    print(json.dumps({"fixed": len(fixed), "total": len(reports), "files": reports}, indent=2))


if __name__ == "__main__":
    main()
