#!/usr/bin/env python3
"""unwash: fix washed-out image and video exports.

A washed-out export almost always has correct pixels and a wrong or missing
colour label, so viewers read the numbers the wrong way. unwash finds which
reading is right, then writes a copy that every viewer reads the same way.

  inspect  Report the colour label and the diagnosis of each file. Writes nothing.
  fix      Write a fixed copy next to each file (name-srgb.ext, name-rec709.ext).

An unlabelled file is never guessed. `fix` needs evidence for it:
  --reference  a capture of the original design; unwash measures which reading
               of the export matches it (one file at a time);
  --assume     the user's word: `p3` (made on a P3 screen or tool) or
               `standard` (pixels are already sRGB / Rec.709, only label them).

Originals are never modified.
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path

import unwash_image as image
import unwash_video as video

OUTPUT_SUFFIXES = ("-srgb", "-p3", "-rec709")


def collect(inputs):
    """Files to process. Folders are scanned one level deep, skipping unwash outputs."""
    known = image.EXTENSIONS | video.EXTENSIONS
    files = []
    for item in map(Path, inputs):
        if item.is_dir():
            files += sorted(p for p in item.iterdir()
                            if p.suffix.lower() in known and not p.stem.endswith(OUTPUT_SUFFIXES))
        elif item.is_file():
            files.append(item)
    return files


def handle(path, command, args):
    module = (image if path.suffix.lower() in image.EXTENSIONS
              else video if path.suffix.lower() in video.EXTENSIONS else None)
    try:
        if module is None:
            return {"file": str(path), "status": f"skipped: {path.suffix or 'no'} extension "
                                                 "is not a supported image or video"}
        if command == "inspect":
            return module.inspect(path)
        common = dict(mode=args.mode, assume=args.assume, reference=args.reference,
                      overwrite=args.overwrite)
        if module is video:
            return video.fix(path, pixel_range=args.range, at=args.at, **common)
        return image.fix(path, **common)
    except (ValueError, OSError) as err:
        return {"file": str(path), "status": f"error: {err}"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("inspect").add_argument("inputs", nargs="+",
                                           help="image or video files, or folders")
    p = sub.add_parser("fix")
    p.add_argument("inputs", nargs="+", help="image or video files, or folders")
    p.add_argument("--assume", choices=["p3", "standard"],
                   help="what unlabelled pixels really are, on the user's word")
    p.add_argument("--reference", help="capture of the original design, for one file")
    p.add_argument("--at", type=float, default=0.0,
                   help="video: time in seconds of the frame the reference shows (default 0)")
    p.add_argument("--range", choices=["limited", "full"],
                   help="video: the range the pixels really use, when the flag is wrong")
    p.add_argument("--mode", choices=["srgb", "tag"], default="srgb",
                   help="images: convert to sRGB (default) or keep P3 and only label it")
    p.add_argument("--zip", help="also bundle the fixed files into this zip")
    p.add_argument("--overwrite", action="store_true", help="replace existing outputs")
    args = ap.parse_args(argv)

    files = collect(args.inputs)
    if not files:
        sys.exit("No supported images or videos found.")
    if args.command == "fix" and args.reference and len(files) != 1:
        sys.exit("--reference works with exactly one file.")

    reports = [handle(f, args.command, args) for f in files]
    if args.command == "inspect":
        print(json.dumps({"files": reports}, indent=2))
        return
    fixed = [r for r in reports if r["status"] == "fixed"]
    if args.zip and fixed:
        with zipfile.ZipFile(args.zip, "w", zipfile.ZIP_DEFLATED) as z:
            for r in fixed:
                z.write(r["output"], Path(r["output"]).name)
    print(json.dumps({"fixed": len(fixed),
                      "needs_evidence": sum(r["status"].startswith("needs-evidence") for r in reports),
                      "total": len(reports), "files": reports}, indent=2))


if __name__ == "__main__":
    main()
