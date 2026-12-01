# unwash

**Your exports aren't badly exported. They lost their colour label. unwash puts it back.**

![Swatches before and after unwash](docs/before-after.png)

## The problem

Mac screens show more colours than the standard web (Display P3 versus sRGB). Framer, Figma, After Effects and other tools often save your image with P3 colour values but without the label that says "these are P3". Browsers, image viewers and social networks then read them as sRGB, and everything looks duller than what you designed.

## What unwash does

- Reads an export with no colour label as Display P3.
- Converts its colours to sRGB and embeds the sRGB label, so it looks the same on every screen and survives platforms that strip labels.
- Writes a copy next to the original (`hero.png` → `hero-srgb.png`). Same size, transparency kept. The original is never touched.
- Leaves alone any file that already has a label: sRGB files are skipped, other labels are used as the source.
- Prints a report for every file: what it found, what it did, and how many pixels were too vivid for sRGB.

## What it doesn't do

It can't guess where an unlabelled file came from. If an export was really sRGB, converting it would over-saturate it. When in doubt, give it a capture of the original design with `--reference`: it measures which reading matches, and only converts if P3 is the right one.

## Install

unwash is an [Agent Skill](https://agentskills.io): one `SKILL.md` plus a Python script. It works in any agent that reads skills (Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot, OpenCode and more). Every option needs Python 3.9+ with `pip install pillow numpy`.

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
python scripts/unwash.py hero.png                          # fix one export
python scripts/unwash.py exports/ --zip fixed.zip          # fix a folder, bundle the results
python scripts/unwash.py hero.png --reference design.png   # convert only if the design proves it's P3
python scripts/unwash.py hero.png --mode tag               # keep P3, just add the missing label
```

## Reading the report

| Field | Meaning |
| --- | --- |
| `status` | `fixed`, or `skipped` / `error` with the reason. |
| `source_profile` | The label found in the file, `none` if missing. |
| `clipped_pixels` | Share of pixels more vivid than sRGB can show (0.15 = 15 %). They are pulled to the nearest sRGB colour. Near 0: no visible difference. Above a few percent, consider `--mode tag` for destinations that respect labels. |
| `reference` | With `--reference`: the colour distance of each reading to your design (lower is closer) and the verdict. |

## srgb or tag?

- **srgb** (default): for the web, social media and client deliveries. Looks right everywhere.
- **tag**: keeps every P3 colour, lossless. Only for places that respect colour labels (modern browsers, Apple apps, Photoshop). Many platforms strip the label on upload, which brings the washed-out look back.

## Limits

8-bit RGB/RGBA images only (PNG, JPG, WebP, TIFF). No 16-bit, no greyscale, no video.

## Tests

```bash
pip install pytest && python -m pytest tests
```

## Licence

Code: MIT. Bundled ICC profiles: [Compact-ICC-Profiles](https://github.com/saucecontrol/Compact-ICC-Profiles) by Clinton Ingram, CC0.
