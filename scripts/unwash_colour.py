"""Colour maths shared by the image and video paths of unwash.

Everything works on 8-bit RGB arrays. One conversion (Display P3 -> sRGB) is
used for images, for video (through a 3D LUT built from it) and for the
reference check, so the three always agree.
"""
import numpy as np

# Linear Display P3 -> linear sRGB (both D65).
P3_TO_SRGB = np.array([
    [1.2249401, -0.2249404, 0.0],
    [-0.0420569, 1.0420571, 0.0],
    [-0.0196376, -0.0786361, 1.0982735],
])
# Linear sRGB -> XYZ (D65), for Lab comparisons.
SRGB_TO_XYZ = np.array([
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
])
D65 = np.array([0.95047, 1.0, 1.08883])
INCONCLUSIVE_DELTA_E = 1.0  # below this gap, two readings look the same
MISMATCH_DELTA_E = 8.0      # above this, the reference shows another picture or framing


def decode(rgb8):
    """sRGB / Display P3 transfer curve (they share it): 8-bit -> linear."""
    v = np.asarray(rgb8, dtype=np.float64) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def encode(lin):
    v = np.clip(lin, 0.0, 1.0)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055) * 255.0


def p3_to_srgb8(rgb8):
    """Display P3 pixel values expressed in sRGB (out-of-gamut colours clipped)."""
    return encode(decode(rgb8) @ P3_TO_SRGB.T)


def clipped_share(rgb8):
    """Share of pixels whose Display P3 colour falls outside sRGB."""
    lin = decode(np.asarray(rgb8).reshape(-1, 3)) @ P3_TO_SRGB.T
    return float(np.any((lin < -1e-4) | (lin > 1 + 1e-4), axis=1).mean())


def to_lab(srgb8):
    xyz = (decode(srgb8) @ SRGB_TO_XYZ.T) / D65
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16,
                     500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], axis=-1)


def closest_reading(readings, reference8):
    """Which reading of the pixels is closest to the reference?

    readings: {name: sRGB 8-bit array}, all the same shape as reference8.
    Returns the mean CIE76 distance of each reading and a verdict: the name of
    the closest one, or "inconclusive" when the two best look the same.
    """
    ref_lab = to_lab(reference8)
    distances = {name: float(np.linalg.norm(to_lab(px) - ref_lab, axis=-1).mean())
                 for name, px in readings.items()}
    ranked = sorted(distances, key=distances.get)
    gap = distances[ranked[1]] - distances[ranked[0]]
    return {"distances": {k: round(v, 2) for k, v in distances.items()},
            "verdict": ranked[0] if gap >= INCONCLUSIVE_DELTA_E else "inconclusive"}


def write_p3_cube(path, size=65):
    """3D LUT (.cube) applying p3_to_srgb8, for ffmpeg's lut3d filter."""
    axis = np.linspace(0.0, 255.0, size)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")  # red varies fastest
    grid = np.stack([r, g, b], axis=-1).reshape(-1, 3)
    out = p3_to_srgb8(grid) / 255.0
    with open(path, "w") as fh:
        fh.write(f"LUT_3D_SIZE {size}\n")
        np.savetxt(fh, out, fmt="%.6f")
