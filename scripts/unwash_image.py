"""Image path of unwash: read the colour label, name the cause, write a fixed copy."""
import struct
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms

import unwash_colour as colour

PROFILES = Path(__file__).resolve().parent.parent / "profiles"
P3_SOURCE = PROFILES / "DisplayP3-v4.icc"
P3_EMBED = PROFILES / "DisplayP3Compat-v2-magic.icc"
SRGB = PROFILES / "sRGB-v2-magic.icc"
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
# Moderately saturated patches: inside sRGB whether they are read as sRGB or P3.
PROBE = np.array([[[180, 120, 90], [90, 180, 120], [120, 90, 180], [128, 128, 128]]], dtype=np.uint8)


# ---------- colour label ----------

def profile_kind(icc_bytes):
    """Classify an ICC profile by what it does to colours, not by its name."""
    try:
        prof = ImageCms.ImageCmsProfile(BytesIO(icc_bytes))
        name = ImageCms.getProfileDescription(prof).strip() or "unnamed profile"
        out = np.asarray(ImageCms.profileToProfile(
            Image.fromarray(PROBE), prof, ImageCms.getOpenProfile(str(SRGB)),
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC, outputMode="RGB")).astype(int)
    except Exception:
        return "unreadable", "unreadable profile"
    if np.abs(out - PROBE).max() <= 2:
        return "srgb", name
    if np.abs(out - colour.p3_to_srgb8(PROBE)).max() <= 3:
        return "p3", name
    return "other", name


def png_chunks(path):
    """IHDR, sRGB and cICP chunks of a PNG (Pillow does not expose cICP)."""
    found = {}
    with open(path, "rb") as fh:
        if fh.read(8) != b"\x89PNG\r\n\x1a\n":
            return found
        while True:
            head = fh.read(8)
            if len(head) < 8:
                break
            length, ctype = struct.unpack(">I4s", head)
            if ctype in (b"IDAT", b"IEND"):
                break
            data = fh.read(length)
            fh.read(4)
            if ctype in (b"IHDR", b"sRGB", b"cICP"):
                found[ctype.decode()] = data
    return found


def read_label(path, img):
    """The colour label of the file: {"source", "kind", "name"}, kind None if absent.

    PNG precedence is cICP, then ICC profile, then sRGB chunk. EXIF ColorSpace
    comes last.
    """
    chunks = png_chunks(path) if img.format == "PNG" else {}
    if "cICP" in chunks:
        primaries, transfer = chunks["cICP"][0], chunks["cICP"][1]
        kind = ("srgb" if primaries == 1 and transfer in (1, 13)
                else "p3" if primaries == 12 and transfer == 13 else "other")
        return {"source": "PNG cICP chunk", "kind": kind,
                "name": f"cICP primaries {primaries}, transfer {transfer}"}
    icc = img.info.get("icc_profile")
    if icc:
        kind, name = profile_kind(icc)
        return {"source": "ICC profile", "kind": kind, "name": name}
    if "sRGB" in chunks:
        return {"source": "PNG sRGB chunk", "kind": "srgb", "name": "sRGB"}
    try:
        if img.getexif().get_ifd(0x8769).get(0xA001) == 1:
            return {"source": "EXIF ColorSpace", "kind": "srgb", "name": "sRGB"}
    except Exception:
        pass
    return {"source": None, "kind": None, "name": "none"}


def webp_is_lossless(path):
    data = Path(path).read_bytes()
    pos = 12
    while pos + 8 <= len(data):
        tag, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        if tag in (b"VP8L", b"VP8 "):
            return tag == b"VP8L"
        pos += 8 + size + (size & 1)
    return False


# ---------- inspect ----------

def inspect(path):
    """Facts and diagnosis for one image. Writes nothing."""
    img = Image.open(path)
    label = read_label(path, img)
    report = {"file": str(path), "kind": "image", "format": img.format,
              "size": list(img.size), "label": label["name"], "label_source": label["source"]}

    unsupported = None
    if getattr(img, "is_animated", False):
        unsupported = "animated image (only the first frame would be kept)"
    elif img.format == "PNG" and png_chunks(path).get("IHDR", b"\0" * 9)[8] == 16:
        unsupported = "16-bit PNG (would be reduced to 8-bit)"
    elif img.mode not in ("RGB", "RGBA"):
        unsupported = f"mode {img.mode} (8-bit RGB or RGBA only)"
    elif label["kind"] == "unreadable":
        unsupported = "its ICC profile cannot be read"
    elif label["source"] == "PNG cICP chunk" and label["kind"] == "other":
        unsupported = f"{label['name']} is not sRGB or Display P3"

    if unsupported:
        report.update(diagnosis="unsupported", detail=unsupported)
    elif label["kind"] == "srgb":
        report.update(diagnosis="standard",
                      detail="Labelled sRGB: every viewer reads it the same way. "
                             "Nothing to fix in the file.")
    elif label["kind"] in ("p3", "other"):
        report.update(diagnosis="wide-gamut",
                      detail=f"Labelled {label['name']}: right in colour-managed viewers, "
                             "washed out wherever the label is ignored or stripped.",
                      next="fix (converts to sRGB)")
    else:
        report.update(diagnosis="unlabelled",
                      detail="No colour label: viewers read it as sRGB. If the pixels are "
                             "really Display P3, that is the washed-out look.",
                      next="fix --reference <capture of the design>, or fix --assume p3 "
                           "if the user confirms a P3 screen or tool")
    return report


# ---------- reference ----------

def as_srgb8(img):
    """Pixels of any RGB image as sRGB 8-bit, honouring its embedded profile."""
    rgb = img.convert("RGB")
    icc = img.info.get("icc_profile")
    if icc and profile_kind(icc)[0] not in ("srgb", "unreadable"):
        rgb = ImageCms.profileToProfile(
            rgb, ImageCms.ImageCmsProfile(BytesIO(icc)), ImageCms.getOpenProfile(str(SRGB)),
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC, outputMode="RGB")
    return np.asarray(rgb)


def compare_dims(width, height, size=256):
    scale = min(1.0, size / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def trim_border(img, tolerance=24):
    """Crop away a uniform border, such as the app chrome around a screenshot."""
    px = np.asarray(img).astype(int)
    border = np.abs(px - px[0, 0]).max(axis=2) <= tolerance
    cols, rows = np.where(border.mean(axis=0) < 0.5)[0], np.where(border.mean(axis=1) < 0.5)[0]
    if cols.size == 0 or rows.size == 0:
        return img
    return img.crop((cols[0], rows[0], cols[-1] + 1, rows[-1] + 1))


def match_reference(reference_path, width, height, compare):
    """Run compare(reference pixels) against the reference and return its result.

    The reference is tried as given, then with a uniform border trimmed, since
    a screenshot usually carries some of the app around the design. A reference
    that matches no reading closely is refused: it shows another picture or
    another framing, and its verdict would be noise.
    """
    opened = Image.open(reference_path)
    profiled = bool(opened.info.get("icc_profile"))
    ref = Image.fromarray(as_srgb8(opened))
    dims, best = compare_dims(width, height), None
    for trimmed, candidate in ((False, ref), (True, trim_border(ref))):
        if trimmed and candidate.size == ref.size:
            continue
        if abs(width / height - candidate.width / candidate.height) / (width / height) > 0.02:
            continue
        result = compare(np.asarray(candidate.resize(dims, Image.LANCZOS)))
        result.update(reference_trimmed=trimmed, reference_profiled=profiled)
        if best is None or min(result["distances"].values()) < min(best["distances"].values()):
            best = result
    if best is None:
        raise ValueError("the reference must show the same framing as the export "
                         f"({width}x{height}); crop it to the design")
    closest = min(best["distances"].values())
    if closest > colour.MISMATCH_DELTA_E:
        raise ValueError("the reference does not show the same picture as the export "
                         f"(closest reading is {closest} away); crop it to the design")
    return best


UNPROFILED = ("the export holds the same numbers as the reference, but the reference carries "
              "no display profile (a Windows screenshot never does), so on a wide-gamut screen "
              "this is exactly what unlabelled P3 looks like")


def reference_check(export, reference_path):
    """Verdict "srgb", "p3" or "inconclusive".

    A reference without an ICC profile holds raw screen numbers. If the export
    equals them, that proves only that the tool wrote what the screen showed:
    true of a correct sRGB export and of unlabelled P3 alike.
    """
    result = _reference_check(export, reference_path)
    if result["verdict"] == "srgb" and not result["reference_profiled"]:
        result.update(verdict="inconclusive", note=UNPROFILED)
    return result


def _reference_check(export, reference_path):
    exp8 = np.asarray(export.convert("RGB").resize(compare_dims(*export.size), Image.LANCZOS))
    readings = {"srgb": exp8, "p3": colour.p3_to_srgb8(exp8)}
    return match_reference(reference_path, export.width, export.height,
                           lambda ref8: colour.closest_reading(readings, ref8))


# ---------- fix ----------

def jpeg_with_icc(data, icc):
    """The same JPEG bytes with an ICC profile segment added: no re-encoding."""
    pos = 2
    while data[pos] == 0xFF and data[pos + 1] in (0xE0, 0xE1):  # keep JFIF and EXIF first
        pos += 2 + struct.unpack(">H", data[pos + 2:pos + 4])[0]
    body = b"ICC_PROFILE\0\x01\x01" + icc
    return data[:pos] + b"\xff\xe2" + struct.pack(">H", len(body) + 2) + body + data[pos:]


def save(img, dest, src, src_path, icc):
    kwargs = {"icc_profile": icc}
    for key in ("exif", "dpi"):
        if src.info.get(key):
            kwargs[key] = src.info[key]
    if src.format == "JPEG":
        kwargs.update(quality=95, subsampling=0)
    elif src.format == "PNG":
        kwargs.update(optimize=True)
    elif src.format == "WEBP":
        kwargs.update(lossless=webp_is_lossless(src_path), quality=95)
    img.save(dest, src.format, **kwargs)


def fix(path, mode="srgb", assume=None, reference=None, overwrite=False):
    """Write a fixed copy next to the image. Never guesses an unlabelled file."""
    report = inspect(path)
    diagnosis = report["diagnosis"]
    if diagnosis == "unsupported":
        report["status"] = f"skipped: {report['detail']}"
        return report
    if diagnosis == "standard":
        report["status"] = "skipped: already sRGB"
        return report

    src = Image.open(path)
    label = read_label(path, src)
    reading = "p3" if label["kind"] == "p3" else "labelled"
    if diagnosis == "unlabelled":
        reading = None
        if reference is not None:
            report["reference"] = reference_check(src, reference)
            if report["reference"]["verdict"] != "inconclusive":
                reading = report["reference"]["verdict"]
        if reading is None and assume is not None:
            reading = {"p3": "p3", "standard": "srgb"}[assume]
        if reading is None:
            report["status"] = ("needs-evidence: no colour label, so sRGB and P3 are both "
                                "possible"
                                + (", and the reference does not tell them apart"
                                   if reference is not None else "")
                                + ". Pass --assume, or a reference that carries its profile")
            return report
    else:
        if assume is not None:
            report["note"] = "--assume ignored: it only applies to unlabelled files"
        if mode == "tag":
            report["status"] = "skipped: already labelled, nothing to add"
            return report

    # reading is now "srgb" (label it), "p3" (convert, or label in tag mode) or "labelled".
    keep_pixels = reading == "srgb" or mode == "tag"
    suffix = "-p3" if (mode == "tag" and reading == "p3") else "-srgb"
    dest = path.with_name(f"{path.stem}{suffix}{path.suffix}")
    if dest.exists() and not overwrite:
        report["status"] = f"skipped: {dest.name} already exists (use --overwrite)"
        return report
    if reading == "p3":
        report["clipped_pixels"] = round(colour.clipped_share(np.asarray(src.convert("RGB"))), 4)

    if keep_pixels:
        icc = SRGB.read_bytes() if reading == "srgb" else P3_EMBED.read_bytes()
        report["action"] = "labelled, pixels untouched"
        if src.format == "JPEG":
            dest.write_bytes(jpeg_with_icc(path.read_bytes(), icc))
        else:
            save(src, dest, src, path, icc)
            if src.format == "WEBP" and not webp_is_lossless(path):
                report["action"] = "labelled, re-encoded once (lossy WebP, quality 95)"
    else:
        icc_in = src.info.get("icc_profile") if label["source"] == "ICC profile" else None
        source = (ImageCms.ImageCmsProfile(BytesIO(icc_in)) if icc_in
                  else ImageCms.getOpenProfile(str(P3_SOURCE)))
        out = ImageCms.profileToProfile(
            src, source, ImageCms.getOpenProfile(str(SRGB)),
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC, outputMode=src.mode)
        save(out, dest, src, path, SRGB.read_bytes())
        report["action"] = "converted to sRGB"

    check = inspect(dest)
    written = Image.open(dest)
    report.update(
        output=str(dest),
        output_label=check["label"],
        same_size=written.size == src.size,
        alpha_kept=(written.mode == "RGBA") == (src.mode == "RGBA"),
        verified=check["diagnosis"] == ("wide-gamut" if suffix == "-p3" else "standard"),
        status="fixed",
    )
    return report
