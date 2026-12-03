---
name: unwash
description: Diagnose and fix washed-out image and video exports. Use whenever an exported PNG, JPG, WebP, MP4 or MOV looks faded, dull, grey, flat or less saturated than it did in the design tool or editor (Figma, Framer, After Effects, Premiere, Sketch, a screen recording), when the same file looks different from one app, browser or platform to another, or when someone mentions P3, sRGB, Rec.709, colour profiles, ICC, colour tags, gamma shift or HDR about an export, even if they never name the cause. Not for creative colour grading or making a correct file "pop".
license: MIT
compatibility: Python 3.9+ with Pillow and NumPy (pip install pillow numpy). Video also needs ffmpeg and ffprobe on the PATH.
---

# unwash

A washed-out export almost always has **correct pixels and a wrong reading**. The file lost, or never had, the label that says what its numbers mean, so each viewer guesses. The job is to find the right reading, then write a copy every viewer reads the same way: sRGB for images, Rec.709 limited range for video.

It follows that the fix is never "add saturation". If the reading is already right, the file is right and nothing is written.

## Hard rules

1. **Inspect before you fix.** Never run `fix` on a file you have not inspected in this conversation.
2. **Never guess an unlabelled file.** Converting sRGB pixels as if they were P3 over-saturates them: a worse defect than the one reported. Evidence, in order: a reference (measured), the user's word, else ask. Never choose `--assume` yourself from a filename, the look of a preview, or a hunch.
3. **Nothing to fix is a valid result.** A `standard` file stays untouched. Say so and point to the viewer-side cause.
4. **Never judge colour by eye.** A rendered preview of an image tells you nothing reliable about saturation. Every claim in your report comes from a number or a label the script printed.
5. **Originals are never modified.** No `--overwrite` unless the user asks for it.

## Sequence

### 1. Inspect

```bash
python <skill-dir>/scripts/unwash.py inspect <files or folders>
```

Writes nothing. Prints, per file, the label found, a `diagnosis`, and the `next` command.

### 2. Name the cause

| `diagnosis` | What it means | Remedy |
| --- | --- | --- |
| `standard` | Labelled sRGB (image) or fully tagged Rec.709 limited (video). The file is right. | None. See "When the file is right". |
| `unlabelled` | No colour label. Viewers assume sRGB / Rec.709. Washed out if the pixels are really Display P3. | Step 3, then `fix`. |
| `wide-gamut` | Labelled P3 or another wide space. Right in colour-managed viewers, washed out wherever the label is ignored or stripped (many platforms, most video players). | `fix` converts to sRGB / Rec.709. |
| `full-range` | Video tagged full range. Players that assume limited show the wrong contrast. | `fix` converts to limited range. |
| `hdr` | HDR video (PQ or HLG). Grey and flat wherever it is shown without HDR support. | `fix` tone-maps to SDR Rec.709. |
| `unsupported` | 16-bit, greyscale, animated, transparent video, exotic tags. | None. Report the reason given. |

A video report may also carry a `range_hint`: the measured luma span contradicts the range flag. It is a lead, not a verdict. Confirm it with a reference, or with the user before passing `--range limited` or `--range full` (the range the pixels really use).

### 3. Evidence, for `unlabelled` files only

**Best: a reference that carries its profile.** A capture of the original design: a screenshot of the canvas, the live page, the editor's viewer. Any size. A uniform border of app chrome around the design is trimmed automatically; anything else must be cropped to the export's framing. The script measures which reading of the export is closest and acts on that.

```bash
python <skill-dir>/scripts/unwash.py fix hero.png --reference design.png
python <skill-dir>/scripts/unwash.py fix promo.mp4 --reference frame.png --at 3.5
```

`--at` is the time in seconds of the frame the capture shows. One file per reference.

A macOS screenshot embeds the display profile, so its verdict is trustworthy. **A Windows screenshot never does**: it holds raw screen numbers. When the export equals those numbers the script answers `inconclusive`, because a correct sRGB export and unlabelled P3 on a wide-gamut screen both look exactly like that. Do not treat `inconclusive` as "the file is fine". Fall back to the user's word.

**Otherwise: the user's word.** Map what they say, do not embellish it:

| The user says | Pass |
| --- | --- |
| Made on a Mac or another P3 screen, in a design tool, and it looks duller than in the app | `--assume p3` |
| Re-imported into the design tool next to the original, the export looks duller there | `--assume p3` |
| The colours are right, I only want it labelled so it stays right | `--assume standard` |
| Neither is clear | Ask, in one message: was it made on a P3 screen and does it look duller than in the app? If they cannot tell, suggest the re-import test above: it settles it on any system. |

### 4. Fix

```bash
python <skill-dir>/scripts/unwash.py fix <files or folders> [--reference capture.png [--at seconds]] [--assume p3|standard] [--range limited|full] [--mode tag] [--zip out.zip]
```

Outputs go next to the originals as `name-srgb.ext` (images) or `name-rec709.ext` (video). Labelled files need no flag. `--assume` only fills in a missing label: on a folder it applies to the unlabelled files, so use it when they all have one origin. A label that exists is only overruled by a measurement (`--reference`).

What each fix costs:

- **Image converted to sRGB**: same size, transparency and EXIF kept. JPEG is re-encoded once at quality 95.
- **Image only labelled** (`--assume standard`, `--mode tag`): pixels untouched. JPEG is not re-encoded. Lossy WebP is, once.
- **Image `--mode tag`**: keeps the P3 pixels and embeds a Display P3 label instead. Lossless and full gamut, but only for destinations that honour profiles. Never for social platforms.
- **Video `--assume standard`**: adds the missing tags. The video stream is not re-encoded.
- **Any other video fix**: re-encodes to H.264 (CRF 16), or ProRes 422 HQ when the source is ProRes. Audio is copied.

### 5. Verify

Every `fixed` entry must show `"verified": true`: the script re-inspected its own output and found it `standard`. With a reference, also read the distances: the chosen reading must be the lowest, and an error saying the reference shows another picture means it needs cropping, not that the export is fine. If `verified` is false or the status is `error`, report the failure as it is. Do not retry with other flags to get a green result.

`verified` proves the file, not the user's screen. Tell the user how to see the result: open the output (the `-srgb`, `-p3` or `-rec709` file) next to the design, in the same viewer. Looking at the original again, or at the design tool's own "sRGB" export, shows the old defect and proves nothing.

### 6. Report

One block per file, in the user's language, in this shape:

```
<file>: <cause in plain words>
Evidence: <label found | reference distances and verdict | "your word that it was made on a P3 screen">
Action: <what was written, or why nothing was>
Loss: <none | N % of pixels were too vivid for sRGB and were clipped | re-encoded>
Output: <path>
Check: open <output> next to the design, in the same viewer
```

`clipped_pixels` is the share of pixels more vivid than sRGB can show (0.15 = 15 %). Near 0: no visible loss. Above a few percent on an image, say that `--mode tag` keeps those colours for destinations that honour profiles.

## When the file is right

`standard` and still washed out means the cause is outside the file. Do not convert anything. The usual suspects, detailed in [references/causes.md](references/causes.md):

- **Only in QuickTime, Safari or Finder preview**: Apple's video gamma. A viewer difference, not a file defect.
- **Duller than the design-tool canvas, while the export is correctly sRGB**: the canvas shows P3 colours that sRGB cannot hold. Fix it in the tool's colour settings, not in the export.
- **Only after upload**: the platform re-encoded it. Deliver sRGB / Rec.709 so there is nothing to strip.

## Limits

Images: 8-bit RGB or RGBA, single frame (PNG, JPG, WebP, TIFF). Video: MP4, MOV, M4V, MKV with a YCbCr stream. An unlabelled file is taken to be either standard or Display P3: another source space (Adobe RGB, Rec.2020 SDR) needs its own profile and is out of scope. A video with wrong tags (P3 pixels under Rec.709 tags) can only be corrected with a reference. HDR tone mapping is an automatic curve, not a grade.

Bundled ICC profiles: Compact-ICC-Profiles by Clinton Ingram, CC0 (`profiles/LICENSE-CC0.txt`).
