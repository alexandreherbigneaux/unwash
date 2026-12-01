# p3-export-fix

A Claude skill that fixes washed-out exports from Framer, Figma, After Effects and other design tools used on Display P3 screens.

On a wide-gamut screen, many tools export P3 pixel values without the profile that describes them. Everything else reads them as sRGB, and the image looks dull. This skill converts them to sRGB (default) or tags them as Display P3, without touching your originals.

## Install

**Claude (app)**: download this repository as a zip and upload it as a skill in Claude's skill settings.

**Claude Code**: clone it into your skills folder.

```bash
git clone https://github.com/alexandreherbigneaux/p3-export-fix ~/.claude/skills/p3-export-fix
```

Then just ask Claude: "my Framer export looks washed out, fix the colours".

## Use without Claude

```bash
pip install pillow
python scripts/p3fix.py exports/ --zip fixed.zip
python scripts/p3fix.py hero.png --mode tag   # keep P3, embed the profile instead
```

Outputs are written next to the originals as `name-srgb.png` (or `name-p3.png`). Existing outputs are never replaced without `--overwrite`.

## Limits

8-bit RGB/RGBA images only (PNG, JPG, WebP, TIFF). No video. Untagged files are assumed to be Display P3, so only run it on exports you know came from a P3 screen.

## Licence

Code: MIT. Bundled ICC profiles: [Compact-ICC-Profiles](https://github.com/saucecontrol/Compact-ICC-Profiles) by Clinton Ingram, CC0.
