# unwash

**Your exports aren't badly exported. They lost their colour label. unwash finds the right reading and puts it back, for images and video.**

![Swatches before and after unwash](docs/before-after.png)

## The problem

A washed-out export almost always has correct pixels and a wrong reading.

- **Images.** Mac screens show more colours than the standard web (Display P3 versus sRGB). Framer, Figma and other tools can save an image with P3 colour values but without the label that says "these are P3". Browsers, viewers and social networks read them as sRGB, and everything looks duller than what you designed.
- **Video.** A video needs tags that say how to turn its numbers back into colours. When they are missing, wrong, or describe something the player ignores (P3, full range, HDR), each player guesses differently.

## What unwash does

1. **Inspects** each file and names the cause, without writing anything.
2. **Refuses to guess.** A file with no label could be sRGB or P3, and converting the wrong way over-saturates it. unwash asks for evidence: a capture of the original design, which it measures, or your word.
3. **Fixes** with the one remedy that matches the cause, on a copy next to the original (`hero.png` → `hero-srgb.png`, `promo.mp4` → `promo-rec709.mp4`).
4. **Verifies** its own output and reports what it did, what it cost, and what it left alone.

| Diagnosis | Meaning | Fix |
| --- | --- | --- |
| `standard` | Labelled sRGB, or fully tagged Rec.709. The file is right. | None |
| `unlabelled` | No label: could be standard or P3. | Needs `--reference` or `--assume` |
| `wide-gamut` | Labelled P3. Washed out where labels are ignored. | Converts to sRGB / Rec.709 |
| `full-range` | Video tagged full range. | Converts to limited range |
| `hdr` | HDR video shown as SDR. | Tone-maps to SDR Rec.709 |
| `unsupported` | 16-bit, greyscale, animated image, transparent video. | None, the reason is reported |

When a file is `standard` and still looks washed out, the cause is the viewer, not the file: [references/causes.md](references/causes.md) explains the QuickTime gamma difference, design-tool canvases and platform re-encoding.

## Install

unwash is an [Agent Skill](https://agentskills.io): one `SKILL.md` plus Python scripts. It works in any agent that reads skills (Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot, OpenCode and more). It needs Python 3.9+ with `pip install pillow numpy`, and `ffmpeg` for video.

**Any agent, one command** (via the [skills CLI](https://github.com/vercel-labs/skills), which picks the right folder for each agent):

```bash
npx skills add alexandreherbigneaux/unwash -g
```

Add `-a codex`, `-a cursor`, `-a claude-code`… to target one agent only.

**By hand**: clone the repo into your agent's skills folder (see its docs), for example in Claude Code:

```bash
git clone https://github.com/alexandreherbigneaux/unwash ~/.claude/skills/unwash
```

**In the Claude app**: download this repository as a zip and upload it as a skill.

Then ask your agent: *"my Framer export looks washed out, fix it"*.

**No agent**: it's a plain command-line tool, see below.

## Use

```bash
python scripts/unwash.py inspect exports/                        # name the cause of each file, write nothing
python scripts/unwash.py fix hero.png --reference design.png     # measure against the design, then fix
python scripts/unwash.py fix promo.mp4 --reference frame.png --at 3.5   # same for video, frame at 3.5 s
python scripts/unwash.py fix exports/ --assume p3 --zip fixed.zip       # your word: made on a P3 screen
python scripts/unwash.py fix clip.mp4 --assume standard          # only add the missing tags, no re-encode
python scripts/unwash.py fix hero.png --assume p3 --mode tag     # image: keep P3, just add the label
```

`--assume` only fills in a missing label. A label that exists is only overruled by a measurement (`--reference`).

To check a fix, open the output (`-srgb`, `-p3`, `-rec709`) next to the design in the same viewer, not the original.

**About `--reference`.** A border of app chrome around the design is trimmed automatically. A macOS screenshot carries its display profile and gives a reliable verdict. A Windows screenshot holds raw screen numbers with no profile: when the export matches it, unwash answers `inconclusive` rather than "fine", and you need `--assume`. Not sure which applies? Re-import the export into your design tool next to the original. Duller there means `--assume p3`.

## Reading the report

| Field | Meaning |
| --- | --- |
| `diagnosis`, `detail` | The cause, in one word and one sentence. |
| `status` | `fixed`, or `skipped` / `needs-evidence` / `error` with the reason. |
| `action` | What was written: converted, re-encoded, or only labelled. |
| `verified` | unwash re-inspected its output and found it standard. |
| `clipped_pixels` | Share of pixels more vivid than sRGB can show (0.15 = 15 %). They are pulled to the nearest sRGB colour. Near 0: no visible difference. |
| `reference` | With `--reference`: the colour distance of each reading to your design (lower is closer) and the verdict. |
| `range_hint` | Video: the measured luma span contradicts the range flag. A lead to confirm, not a verdict. |

## What each fix costs

- **Image to sRGB**: same size, transparency and EXIF kept. JPEG is re-encoded once at quality 95.
- **Image only labelled** (`--assume standard`): pixels untouched, JPEG is not re-encoded.
- **Image `--mode tag`**: lossless, keeps every P3 colour. Only for places that honour colour labels (modern browsers, Apple apps, Photoshop). Many platforms strip the label on upload, which brings the washed-out look back.
- **Video `--assume standard`**: adds tags, the video stream is untouched.
- **Any other video fix**: re-encodes to H.264 (CRF 16), or ProRes 422 HQ when the source is ProRes. Audio is copied.

## Limits

Images: 8-bit RGB/RGBA, single frame (PNG, JPG, WebP, TIFF). No 16-bit, greyscale or animation. Video: MP4, MOV, M4V, MKV with a YCbCr stream, no transparency. An unlabelled file is taken to be either standard or Display P3. HDR tone mapping is an automatic curve, not a grade.

## Tests

```bash
pip install pytest && python -m pytest tests
```

The video tests need `ffmpeg` and are skipped without it.

## Licence

Code: MIT. Bundled ICC profiles: [Compact-ICC-Profiles](https://github.com/saucecontrol/Compact-ICC-Profiles) by Clinton Ingram, CC0.
