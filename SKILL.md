---
name: unwash
description: Unwash P3 exports. Fix washed-out, desaturated or dull image exports from Framer, Figma, After Effects, Sketch or any design tool used on a wide-gamut (Display P3) screen such as a MacBook, iMac or Studio Display. Use whenever someone says an exported PNG, JPG or WebP looks faded, less saturated or different from what they saw in the app, mentions P3, sRGB, colour profiles or ICC, or asks to "fix the colours" of an export, even if they never name the cause.
license: MIT
compatibility: Python 3.9+ with Pillow (pip install pillow). Images only, 8-bit RGB or RGBA.
---

# unwash

## Why exports look washed out

On a Display P3 screen, design tools often write the pixel values they show on screen without embedding the Display P3 profile that gives those values their meaning. Even exports set to "P3" can lose it. Browsers, image viewers and social platforms then read the numbers as sRGB, a smaller gamut, and every colour comes out duller.

The fix is to tell the file what its numbers mean, or to convert them to sRGB values that look the same everywhere.

## Before running

The repair assumes untagged pixels are Display P3. That holds for exports made on a P3 screen, but a file that really is sRGB would come out over-saturated. So confirm one of these before converting:
- the user says the file came from a P3 screen or design tool and looks duller than in the app;
- or a side-by-side with the original design, a screenshot of the app, or the live site shows the export is duller.

If neither is clear, ask. Files that already carry a profile are never guessed: the script skips sRGB files and uses any other embedded profile as the source.

## Run

```bash
python <skill-dir>/scripts/p3fix.py <files or folders> [--mode srgb|tag] [--zip out.zip] [--overwrite]
```

- `--mode srgb` (default): convert to sRGB and embed an sRGB profile. Use for the web, social media, client deliveries, anything where you don't control the viewer. Out-of-sRGB colours are clipped, which is usually invisible on UI and photo work.
- `--mode tag`: keep the pixels and embed a Display P3 profile. Lossless and keeps the full gamut, but only colour-managed apps (modern browsers, Apple apps, Photoshop) show it right, and many platforms strip the profile on upload. Use it when the user wants to keep P3 or controls where the file is shown.

The script never touches originals: it writes `name-srgb.ext` (or `name-p3.ext`) next to each file, at the same size, keeping transparency. It refuses to replace an existing output unless `--overwrite` is passed. It prints a JSON report per file: source profile, output profile, size check, alpha check, status.

## After running

1. Read the report. Tell the user which files were fixed, which were skipped and why.
2. Open one fixed file next to its original and look: colours should be richer, not shifted in hue. If you have a reference (the design or the live site), compare the same coloured area.
3. For a batch, offer the `--zip` bundle.

## Limits

- 8-bit RGB/RGBA only. 16-bit PNG/TIFF and greyscale files are reported as skipped.
- Images only. Washed-out video exports (After Effects, QuickTime gamma tags) need a different fix that this skill does not cover.
- Display P3 is assumed for untagged files. If the source used another space (Adobe RGB, Rec. 2020), convert with that profile instead.

Bundled ICC profiles come from Compact-ICC-Profiles by Clinton Ingram, released under CC0 (`profiles/LICENSE-CC0.txt`).
