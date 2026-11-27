"""Linear-power CFAR with masked square-ring box statistics and 8-connected blobs."""

from __future__ import annotations

import numpy as np
from rasterio.features import geometry_mask, shapes
from rasterio.transform import Affine
from shapely.geometry import shape


def box_sum(values, radius):
    """Clipped square sums in O(image pixels), independent of the box area.

    Zero padding applies outside the image. Mask counts use this same filter,
    so image edges and excluded pixels never enter the denominator.
    """
    values = np.asarray(values, dtype="float64")
    integral = np.pad(values, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    rows, cols = np.indices(values.shape, sparse=True)
    top, bottom = np.maximum(rows - radius, 0), np.minimum(rows + radius + 1, values.shape[0])
    left, right = np.maximum(cols - radius, 0), np.minimum(cols + radius + 1, values.shape[1])
    return integral[bottom, right] - integral[top, right] - integral[bottom, left] + integral[top, left]


def ring_statistics(power, valid, guard_radius, background_radius):
    """Population mean/std from valid ring pixels, excluding the whole guard square."""
    values = np.where(valid, power, 0).astype("float64")

    def ring(array):
        return box_sum(array, background_radius) - box_sum(array, guard_radius)

    count = np.rint(ring(valid)).astype("int32")
    total, squares = ring(values), ring(values * values)
    mean = np.divide(total, count, out=np.zeros_like(total), where=count > 0)
    variance = np.divide(squares, count, out=np.zeros_like(total), where=count > 0) - mean * mean
    return mean, np.sqrt(np.maximum(variance, 0)), count


def candidates(power, sea, settings):
    """Return centroids, lengths and peak signal/background ratios for sea blobs.

    Length is the longest side of the minimum rotated rectangle around the
    pixel footprints (including their extent), rather than centre-to-centre
    distance. Candidate loops operate on blobs; thresholding has no pixel loops.
    """
    power, sea = np.asarray(power, dtype="float64"), np.asarray(sea, dtype=bool)
    if power.ndim != 2 or power.shape != sea.shape:
        raise ValueError("VV and sea mask must be matching two-dimensional arrays")
    valid = sea & np.isfinite(power) & (power > 0)
    mean, std, count = ring_statistics(power, valid, settings["guard_radius_px"],
                                       settings["background_radius_px"])
    bright = (valid & (count >= settings["min_background_pixels"]) & (mean > 0)
              & (power > mean + settings["k"] * std))
    result = []
    for geometry, _ in shapes(bright.astype("uint8"), mask=bright, connectivity=8):
        polygon = shape(geometry)
        pixels = round(polygon.area)
        if pixels < settings["min_blob_pixels"]:
            continue
        left, top, right, bottom = map(int, polygon.bounds)
        local = geometry_mask([geometry], out_shape=(bottom - top, right - left),
                              transform=Affine.translation(left, top), invert=True)
        region = np.s_[top:bottom, left:right]
        ratios = power[region][local] / mean[region][local]
        corners = np.asarray(polygon.convex_hull.minimum_rotated_rectangle.exterior.coords)
        length = float(np.linalg.norm(np.diff(corners, axis=0), axis=1).max())
        result.append(dict(pixel_row=float(polygon.centroid.y - .5),
                           pixel_col=float(polygon.centroid.x - .5), pixel_count=pixels,
                           length_px=length, length_m=length * settings["pixel_size_m"],
                           confidence=float(10 * np.log10(ratios.max()))))
    return sorted(result, key=lambda item: (item["pixel_row"], item["pixel_col"]))
