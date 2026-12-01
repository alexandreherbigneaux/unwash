---
name: unwash
description: Unwash P3 exports. Fix washed-out, desaturated or dull image exports from Framer, Figma, After Effects, Sketch or any design tool used on a wide-gamut (Display P3) screen such as a MacBook, iMac or Studio Display. Use whenever someone says an exported PNG, JPG or WebP looks faded, less saturated or different from what they saw in the app, mentions P3, sRGB, colour profiles or ICC, or asks to "fix the colours" of an export, even if they never name the cause.
license: MIT
compatibility: Python 3.9+ with Pillow and NumPy (pip install pillow numpy). Images only, 8-bit RGB or RGBA.
---

# unwash

## Why exports look washed out

On a Display P3 screen, design tools often save the pixel values they show without embedding the Display P3 profile that gives those values their meaning. Even exports set to "P3" can lose it. Browsers, viewers and social platforms then read the numbers as sRGB, a smaller gamut, and every colour comes out duller. The fix is to convert the values to sRGB (or to label them as P3).

## Decide whether the file is really P3

The script reads unlabelled pixels as Display P3. A file that is really sRGB would come out over-saturated, so establish the source first:

1. **Best: a reference.** If the user has the original design (a screenshot of the Figma/Framer canvas, the live page, the source file exported with its profile), run with `--reference`. The script compares both readings of the export with it and only converts when P3 is closer. Same framing is required; size can differ.
2. **Otherwise: the user's word.** The export came from a P3 screen or design tool and looks duller than in the app. If neither is clear, ask before converting.

Files that already carry a profile are never guessed: sRGB files are skipped, any other profile is used as the source.

## Run

```bash
python <skill-dir>/scripts/unwash.py <files or folders> [--reference design.png] [--mode srgb|tag] [--zip out.zip] [--overwrite]
```

- `--mode srgb` (default): convert to sRGB and embed an sRGB profile. Right for the web, social media and client deliveries.
- `--mode tag`: keep the pixels, embed a Display P3 profile. Lossless, full gamut, but only colour-managed viewers show it and many platforms strip the profile.
- `--reference` takes one export at a time.

Originals are never modified. Outputs go next to them as `name-srgb.ext` or `name-p3.ext`, same size, transparency kept. Existing outputs are not replaced without `--overwrite`.

## Read the report and tell the user

The script prints JSON per file. Report in plain words:
- what was fixed, what was skipped and why;
- with `--reference`: the verdict and the two distances (lower is closer to the design). An `inconclusive` verdict means both readings look alike: nothing to fix that would show;
- `clipped_pixels`: the share of pixels too vivid for sRGB. Near 0 means no visible loss. Above a few percent (saturated reds, greens, blues), mention that `--mode tag` keeps those colours for destinations that respect profiles.

Then open one fixed file next to its original: colours should be richer, not shifted in hue.

## Limits

8-bit RGB/RGBA only; 16-bit and greyscale files are reported as skipped. Images only: washed-out video exports need a different fix. Untagged files are assumed Display P3; another source space (Adobe RGB, Rec. 2020) needs its own profile.

Bundled ICC profiles: Compact-ICC-Profiles by Clinton Ingram, CC0 (`profiles/LICENSE-CC0.txt`).
