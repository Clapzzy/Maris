"""Linear-power CFAR with masked square-ring box statistics and 8-connected blobs."""

from __future__ import annotations

import numpy as np
from rasterio.features import geometry_mask, shapes
from rasterio.transform import Affine
from rasterio.windows import Window
from scipy import ndimage
from scipy.special import gammainccinv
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


def gamma_threshold(mean, std, settings):
    """Gamma intensity quantile with moment-fitted equivalent number of looks.

    Shape L = mean**2 / variance and scale = mean/L. The upper regularized
    incomplete gamma is the survival function, so invert PFA directly (never
    1-PFA, which loses precision). This is a plug-in clutter model: fitted
    parameters and correlated radar pixels do not guarantee an empirical PFA.
    Bounds keep nearly constant or heterogeneous rings numerically finite.
    """
    looks = np.divide(np.square(mean), np.square(std),
                      out=np.full_like(mean, settings["max_looks"], dtype=float),
                      where=std > 0)
    looks = np.clip(looks, settings["min_looks"], settings["max_looks"])
    return mean * gammainccinv(looks, settings["pfa"]) / looks


def threshold_pixels(power, valid, settings):
    mean, std, count = ring_statistics(power, valid, settings["guard_radius_px"],
                                       settings["background_radius_px"])
    eligible = valid & (count >= settings["min_background_pixels"]) & (mean > 0)
    bright = np.zeros(valid.shape, dtype=bool)
    # Quantiles only for eligible sea samples; land does not cost a Gamma solve.
    bright[eligible] = power[eligible] > gamma_threshold(mean[eligible], std[eligible], settings)
    return bright, mean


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
    bright, mean = threshold_pixels(power, valid, settings)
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
        confidence = float(10 * np.log10(ratios.max()))
        if confidence < settings["min_peak_contrast_db"]:
            continue
        corners = np.asarray(polygon.convex_hull.minimum_rotated_rectangle.exterior.coords)
        length = float(np.linalg.norm(np.diff(corners, axis=0), axis=1).max())
        result.append(dict(pixel_row=float(polygon.centroid.y - .5),
                           pixel_col=float(polygon.centroid.x - .5), pixel_count=pixels,
                           length_px=length, length_m=length * settings["pixel_size_m"],
                           confidence=confidence))
    return sorted(result, key=lambda item: (item["pixel_row"], item["pixel_col"]))


def tiled_candidates(power, mask, settings):
    """Read bounded halo windows; merge 8-connected blobs on the live frontier.

    Only tile arrays and components touching unprocessed pixels stay in memory.
    A component stores additive area/centroid sums, peak SNR and its convex hull:
    these suffice for exactly the same measurements as the whole-blob polygon.
    Small fragments must survive until their entire component is complete.
    """
    size, halo = settings["tile_size_px"], settings["background_radius_px"]
    height, width = power.height, power.width
    components, frontier, result = {}, {}, []
    counts = dict(sea_pixels=0, valid_sea_pixels=0)
    next_id = 0

    def finish(item):
        if item["count"] < settings["min_blob_pixels"]:
            return
        confidence = float(10 * np.log10(item["peak"]))
        if confidence < settings["min_peak_contrast_db"]:
            return
        corners = np.asarray(item["hull"].minimum_rotated_rectangle.exterior.coords)
        length = float(np.linalg.norm(np.diff(corners, axis=0), axis=1).max())
        result.append(dict(pixel_row=item["row_sum"] / item["count"] - .5,
                           pixel_col=item["col_sum"] / item["count"] - .5,
                           pixel_count=item["count"], length_px=length,
                           length_m=length * settings["pixel_size_m"],
                           confidence=confidence))

    for y in range(0, height, size):
        for x in range(0, width, size):
            h, w = min(size, height-y), min(size, width-x)
            top, left = max(0, y-halo), max(0, x-halo)
            window = Window(left, top, min(width, x+w+halo)-left,
                            min(height, y+h+halo)-top)
            vv = power.read(1, window=window).astype("float64")
            sea = mask.read(1, window=window)
            if not ((sea == 0) | (sea == 1)).all():
                raise ValueError("mask.tif must use 1=valid sea and 0=excluded")
            valid = sea.astype(bool) & np.isfinite(vv) & (vv > 0)
            bright, mean = threshold_pixels(vv, valid, settings)
            core = np.s_[y-top:y-top+h, x-left:x-left+w]
            counts["sea_pixels"] += int(np.count_nonzero(sea[core]))
            counts["valid_sea_pixels"] += int(np.count_nonzero(valid[core]))
            bright = bright[core]
            labels, n = ndimage.label(bright, structure=np.ones((3, 3)))
            ratios = np.divide(vv[core], mean[core], out=np.zeros((h, w)), where=bright)
            peaks = ndimage.maximum(ratios, labels, np.arange(1, n+1)) if n else []
            ids = np.zeros(n+1, dtype="int64")
            for geometry, label in shapes(labels, mask=bright, connectivity=8,
                                           transform=Affine.translation(x, y)):
                label = int(label)
                polygon = shape(geometry)
                next_id += 1
                ids[label] = next_id
                area = round(polygon.area)
                components[next_id] = dict(count=area, row_sum=polygon.centroid.y * area,
                    col_sum=polygon.centroid.x * area, hull=polygon.convex_hull,
                    peak=float(peaks[label-1]))

            parents = {}

            def root(value):
                trail = []
                while value in parents:
                    trail.append(value)
                    value = parents[value]
                for old in trail:
                    parents[old] = value
                return value

            def merge(a, b):
                a, b = root(a), root(b)
                if a == b:
                    return
                first, second = components[a], components.pop(b)
                for key in ("count", "row_sum", "col_sum"):
                    first[key] += second[key]
                first["peak"] = max(first["peak"], second["peak"])
                first["hull"] = first["hull"].union(second["hull"]).convex_hull
                parents[b] = a

            # Boundary loops only; ring filtering and labelling operate on arrays.
            border = [(0, col) for col in range(w)] + [(row, 0) for row in range(1, h)]
            for row, col in border:
                ident = int(ids[labels[row, col]])
                if not ident:
                    continue
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        other = frontier.get((y+row+dy, x+col+dx))
                        if other:
                            merge(ident, other)
            for row, col in ([(h-1, col) for col in range(w)]
                             + [(row, w-1) for row in range(h-1)]):
                ident = int(ids[labels[row, col]])
                if ident:
                    frontier[y+row, x+col] = ident

            # Processed pixels form a staircase. Its furthest down/right neighbour
            # decides whether a boundary pixel can still touch any future tile.
            frontier = {point: root(ident) for point, ident in frontier.items()
                        if not (min(point[0]+1, height-1) < y
                                or (min(point[0]+1, height-1) < y+h
                                    and min(point[1]+1, width-1) < x+w))}
            active = set(frontier.values())
            for ident in list(components):
                if ident not in active:
                    finish(components.pop(ident))
    return sorted(result, key=lambda item: (item["pixel_row"], item["pixel_col"])), counts
