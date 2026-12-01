#!/usr/bin/env python3
"""Fix washed-out exports made on a Display P3 screen.

Design tools (Framer, Figma, After Effects...) often write the P3 pixel values
of a wide-gamut screen without embedding the matching ICC profile. Viewers then
read those values as sRGB and the image looks desaturated.

Modes:
  srgb (default)  Read untagged pixels as Display P3, convert them to sRGB and
                  embed an sRGB profile. Looks right everywhere, including apps
                  and platforms that ignore or strip profiles.
  tag             Keep the pixels and embed a Display P3 profile. Lossless and
                  keeps the wide gamut, but only colour-managed viewers show it
                  right.

Files that already carry a profile are never guessed: an sRGB file is skipped,
any other profile is used as the conversion source. Originals are never
modified; outputs are written next to them with a suffix.
"""
import argparse
import json
import sys
import zipfile
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageCms

HERE = Path(__file__).resolve().parent.parent / "profiles"
P3_SOURCE = HERE / "DisplayP3-v4.icc"
P3_EMBED = HERE / "DisplayP3Compat-v2-magic.icc"
SRGB = HERE / "sRGB-v2-magic.icc"
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}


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


def save(img, dest, fmt, icc, src_info):
    kwargs = {"icc_profile": icc}
    if fmt == "JPEG":
        kwargs.update(quality=95, subsampling=0)
    elif fmt == "PNG":
        kwargs.update(optimize=True)
    elif fmt == "WEBP":
        kwargs.update(lossless=bool(src_info.get("lossless")), quality=95)
    img.save(dest, fmt, **kwargs)


def process(path, mode, suffix, overwrite):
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

    dest = path.with_name(f"{path.stem}{suffix}{path.suffix}")
    if dest.exists() and not overwrite:
        report["status"] = f"skipped: {dest.name} already exists (use --overwrite)"
        return report

    if mode == "tag":
        if name is not None:
            report["status"] = "skipped: already tagged, nothing to add"
            return report
        save(src, dest, fmt, P3_EMBED.read_bytes(), src.info)
    else:
        source = (ImageCms.ImageCmsProfile(BytesIO(icc_in)) if icc_in
                  else ImageCms.getOpenProfile(str(P3_SOURCE)))
        target = ImageCms.getOpenProfile(str(SRGB))
        out = ImageCms.profileToProfile(
            src, source, target,
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
            outputMode=src.mode)
        save(out, dest, fmt, SRGB.read_bytes(), src.info)

    check = Image.open(dest)
    report.update(
        output=str(dest),
        output_profile=profile_name(check.info.get("icc_profile")),
        same_size=check.size == src.size,
        alpha_kept=(check.mode == "RGBA") == (src.mode == "RGBA"),
        status="fixed",
    )
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="image files or folders")
    ap.add_argument("--mode", choices=["srgb", "tag"], default="srgb")
    ap.add_argument("--suffix", help="output suffix (default -srgb or -p3)")
    ap.add_argument("--zip", help="also bundle the fixed files into this zip")
    ap.add_argument("--overwrite", action="store_true", help="replace existing outputs")
    args = ap.parse_args()
    suffix = args.suffix or ("-srgb" if args.mode == "srgb" else "-p3")

    files = []
    for item in map(Path, args.inputs):
        if item.is_dir():
            files += sorted(p for p in item.iterdir() if p.suffix.lower() in EXTENSIONS)
        elif item.is_file():
            files.append(item)
    if not files:
        sys.exit("No supported images found.")

    reports = [process(f, args.mode, suffix, args.overwrite) for f in files]
    fixed = [r for r in reports if r["status"] == "fixed"]
    if args.zip and fixed:
        with zipfile.ZipFile(args.zip, "w", zipfile.ZIP_DEFLATED) as z:
            for r in fixed:
                z.write(r["output"], Path(r["output"]).name)
    print(json.dumps({"fixed": len(fixed), "total": len(reports), "files": reports}, indent=2))


if __name__ == "__main__":
    main()
