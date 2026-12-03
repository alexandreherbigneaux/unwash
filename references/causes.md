# Causes of a washed-out export

Read this when `inspect` says `standard` and the user still sees a washed-out result, or when you need to explain a diagnosis.

## Causes inside the file (unwash fixes these)

### Unlabelled Display P3 pixels

A wide-gamut screen (MacBook, iMac, Studio Display, recent iPhone) shows more saturated colours than sRGB. A design tool working in the screen's space can write those P3 numbers to disk without the Display P3 profile that gives them meaning. Every viewer then reads the numbers as sRGB, a smaller space, and every colour lands closer to grey. Hue barely moves; saturation drops. Reds, oranges and greens lose the most.

Fix: read the numbers as P3, convert to sRGB, embed the sRGB label.

### Labelled wide gamut, label dropped later

The file is correct and carries its P3 profile, but something downstream ignores or strips it: a social platform's upload pipeline, an image optimiser, an email client, most video players. From that point it behaves like the unlabelled case.

Fix: convert to sRGB / Rec.709 so the file no longer depends on its label.

### Video with missing colour tags

A video stream stores YCbCr, not RGB. Turning it back into RGB needs three facts: primaries, transfer curve, matrix. When they are absent each player picks defaults, and the defaults differ between players and between resolutions.

Fix: if the pixels are standard, write the Rec.709 tags (no re-encode). If the pixels are P3, convert.

### Full range against limited range

Most video stores black at 16 and white at 235 (limited range). Some exports use 0 to 255 (full range). Two failures:

- limited-range pixels read as full: blacks are grey, whites are dull. This is a washed-out look.
- full-range pixels read as limited: blacks crushed, highlights clipped. Too much contrast.

`inspect` measures the luma span and prints a `range_hint` when it contradicts the flag. Fix: deliver limited range, correctly flagged.

### HDR shown as SDR

iPhone footage, screen recordings on an HDR display and HDR exports use the PQ or HLG curves with Rec.2020 primaries. Shown by anything that ignores those tags, the picture is grey and flat.

Fix: tone-map to SDR Rec.709. The curve is automatic (Hable): correct, not a creative grade.

## Causes outside the file (nothing to convert)

### QuickTime, Safari and Finder preview on a Mac

Apple's players decode Rec.709 video with a gamma of about 1.96. Chrome, Firefox, VLC, Premiere and most TVs effectively use 2.2 to 2.4. The same correct file therefore looks lighter and flatter in QuickTime Player than in the editor it came from.

How to recognise it: the file is `standard`, and it looks washed out in QuickTime or Safari but right in Chrome or VLC on the same machine.

What to tell the user: the file is right. Check the result where the audience will watch it. Re-tagging the file to please QuickTime shifts it everywhere else.

### The design-tool canvas shows more than sRGB can hold

The export is correctly sRGB, but the canvas was showing P3. Colours that only exist in P3 cannot survive an sRGB export, so the export is duller than the canvas however it is written.

How to recognise it: the export is labelled sRGB, and it matches itself in every viewer, but not the canvas.

What to tell the user: set the document's colour profile to sRGB so the canvas shows what will ship, or export in Display P3 for destinations that honour it.

### The platform re-encodes

Social networks and many CMS pipelines recompress uploads and strip profiles. An sRGB / Rec.709 file has nothing to lose there. If a `standard` file changes after upload, the change is the platform's compression, not a colour-label problem.

### One app manages colour, the other does not

On a wide-gamut screen, two apps can show the same unlabelled file differently. An app that manages colour reads it as sRGB and converts it for the screen: the result is duller. An app that does not sends the numbers straight to the screen, where they display as P3. Measured on Windows with a wide-gamut screen: a Framer canvas showed an unlabelled export with its raw numbers, while the Photos viewer showed it converted from sRGB, visibly duller.

How to recognise it: the export looks right in the design tool and washed out in the system viewer, the browser or after upload.

What it means: the design was judged in P3, so the export holds unlabelled P3 numbers. This is the first cause above, not a viewer bug: `--assume p3`.

### Two screens

An sRGB screen cannot show what a P3 screen shows. A correct file looks less saturated on the sRGB screen. Nothing to fix.

## Screenshots as evidence

A screenshot records the numbers sent to the screen. Whether it can prove anything depends on its label.

- **macOS** embeds the display's profile in every screenshot. Converted to sRGB, it shows what the author really saw, so comparing it with the export settles sRGB against P3.
- **Windows** writes the raw numbers and marks them sRGB whatever the screen is. If the design tool works in P3, the screenshot and the export hold the same numbers, and that equality is true whether the export is right or washed out. unwash reports `inconclusive`.

The test that works everywhere: re-import the export into the design tool next to the original. The tool reads the unlabelled export as sRGB and shows it inside its own colour space. If it looks duller than the original there, the export holds P3 numbers without their label: `--assume p3`. If the two match, the export is right: `--assume standard`.

Measured on real Framer exports (Windows, 4x PNG and JPG): the "sRGB" and "P3" export options produced the same pixels and no label at all. Do not infer anything from the option the user picked.

## Why unwash never guesses

For an unlabelled file the two readings are both valid files. Nothing in the pixels says which one the author saw. Converting a true sRGB file as P3 over-saturates it, which is harder to notice and worse to ship than a dull export. So the evidence has to come from outside the file: a capture of the original, or the author's word.
