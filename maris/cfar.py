"""Linear-power CFAR with masked square-ring box statistics and 8-connected blobs."""

from __future__ import annotations

import numpy as np
from rasterio.features import geometry_mask, shapes
from rasterio.transform import Affine
from rasterio.windows import Window
from scipy import ndimage
from scipy.special import gammainccinv
from shapely.geometry import shape
from shapely.ops import unary_union
from shapely.strtree import STRtree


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


def merge_candidates(items, settings):
    """Cluster accepted blobs using original centres/lengths, then measure unions.

    Distances use nominal pixel sampling. Dilation is Euclidean on the actual
    footprints, including concavities; it does not inflate the reported length.
    Links are transitive and fixed before merging, independent of tile order.
    Only accepted blob geometries are retained, never a scene-sized label grid.
    """
    if not items:
        return []
    scale = settings["pixel_size_m"]
    distance = settings.get("merge_distance_m", 0) / scale
    factor = settings.get("merge_length_factor", 0)
    dilation = settings.get("merge_blob_dilation_m", 0) / scale
    radius = max(distance, factor * max(v["length_px"] for v in items), 2*dilation)
    tree = STRtree([v["_geometry"].envelope for v in items])
    parents = list(range(len(items)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for i, first in enumerate(items):
        bounds = first["_geometry"].envelope.buffer(radius).envelope
        for j in tree.query(bounds):
            j = int(j)
            if j <= i:
                continue
            second = items[j]
            separation = np.hypot(first["pixel_row"] - second["pixel_row"],
                                  first["pixel_col"] - second["pixel_col"])
            limit = max(distance, factor * max(first["length_px"], second["length_px"]))
            if (separation <= limit or
                    first["_geometry"].distance(second["_geometry"]) <= 2*dilation):
                parents[root(j)] = root(i)
    groups = {}
    for i, item in enumerate(items):
        groups.setdefault(root(i), []).append(item)
    result = []
    for group in groups.values():
        item = dict(group[0])
        if len(group) > 1:
            # Highest VV power wins; equal powers use the first row/column.
            peak = max(v["_brightest"] for v in group)
            geometry = unary_union([v["_geometry"] for v in group])
            corners = np.asarray(geometry.convex_hull.minimum_rotated_rectangle.exterior.coords)
            length = float(np.linalg.norm(np.diff(corners, axis=0), axis=1).max())
            item.update(pixel_row=-peak[1], pixel_col=-peak[2],
                        pixel_count=sum(v["pixel_count"] for v in group),
                        length_px=length, length_m=length*scale,
                        confidence=max(v["confidence"] for v in group))
        del item["_geometry"], item["_brightest"]
        result.append(item)
    return sorted(result, key=lambda v: (v["pixel_row"], v["pixel_col"]))


def vh_exceedances(vh, sea, settings):
    """Independent VH Gamma CFAR, using finite positive VH sea background."""
    if vh is None or np.shape(vh) != sea.shape:
        raise ValueError("VH and sea mask must be matching two-dimensional arrays")
    vh = np.asarray(vh, dtype="float64")
    valid = sea & np.isfinite(vh) & (vh > 0)
    return threshold_pixels(vh, valid, settings)[0]


def passes_peak_floor(peak, settings):
    """Test native linear peak in dB without exponent overflow at extreme floors."""
    floor = settings["min_peak_vv_db"]
    return floor is None or 10 * np.log10(peak) > floor


def candidates(power, sea, settings, vh=None):
    """Return positions, union lengths and peak contrast for clustered sea blobs.

    Length is the longest side of the minimum rotated rectangle around the
    pixel footprints (including their extent), rather than centre-to-centre
    distance. Candidate loops operate on blobs; thresholding has no pixel loops.
    If VH agreement is enabled, supply matching native linear VH samples.
    """
    power, sea = np.asarray(power, dtype="float64"), np.asarray(sea, dtype=bool)
    if power.ndim != 2 or power.shape != sea.shape:
        raise ValueError("VV and sea mask must be matching two-dimensional arrays")
    valid = sea & np.isfinite(power) & (power > 0)
    bright, mean = threshold_pixels(power, valid, settings)
    vh_bright = vh_exceedances(vh, sea, settings) if settings["require_vh_cfar"] else None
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
        if not passes_peak_floor(power[region][local].max(), settings):
            continue
        if vh_bright is not None and not vh_bright[region][local].any():
            continue
        corners = np.asarray(polygon.convex_hull.minimum_rotated_rectangle.exterior.coords)
        length = float(np.linalg.norm(np.diff(corners, axis=0), axis=1).max())
        peak_row, peak_col = np.unravel_index(np.argmax(np.where(local, power[region], -np.inf)), local.shape)
        result.append(dict(_geometry=polygon,
                           _brightest=(float(power[top+peak_row, left+peak_col]),
                                       -float(top+peak_row), -float(left+peak_col)),
                           pixel_row=float(polygon.centroid.y - .5),
                           pixel_col=float(polygon.centroid.x - .5), pixel_count=pixels,
                           length_px=length, length_m=length * settings["pixel_size_m"],
                           confidence=confidence))
    return merge_candidates(result, settings)


def tiled_candidates(power, mask, settings):
    """Read bounded halo windows; merge 8-connected blobs on the live frontier.

    Tile arrays are bounded; active components and accepted blob footprints
    survive for connectivity and spatial merging. A component stores area,
    centroid sums, peak SNR, brightest pixel and its actual footprint.
    Small fragments must survive until their entire component is complete.
    Absolute VV and optional coincident VH guards run before spatial clustering.
    """
    size, halo = settings["tile_size_px"], settings["background_radius_px"]
    height, width = power.height, power.width
    components, frontier, result = {}, {}, []
    counts = dict(sea_pixels=0, valid_sea_pixels=0)
    guards = dict(before=0, removed_by_vv_peak_floor=0, removed_by_vh_cfar=0, after=0)
    counts["candidate_guards"] = guards
    next_id = 0

    def finish(item):
        if item["count"] < settings["min_blob_pixels"]:
            return
        confidence = float(10 * np.log10(item["peak"]))
        if confidence < settings["min_peak_contrast_db"]:
            return
        guards["before"] += 1
        if not passes_peak_floor(item["brightest"][0], settings):
            guards["removed_by_vv_peak_floor"] += 1
            return
        if settings["require_vh_cfar"] and not item["vh_agreement"]:
            guards["removed_by_vh_cfar"] += 1
            return
        guards["after"] += 1
        corners = np.asarray(item["geometry"].convex_hull.minimum_rotated_rectangle.exterior.coords)
        length = float(np.linalg.norm(np.diff(corners, axis=0), axis=1).max())
        result.append(dict(_geometry=item["geometry"], _brightest=item["brightest"],
                           pixel_row=item["row_sum"] / item["count"] - .5,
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
            vh_bright = (vh_exceedances(power.read(2, window=window), sea.astype(bool), settings)
                         if settings["require_vh_cfar"] else None)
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
                bx0, by0, bx1, by1 = map(int, polygon.bounds)
                region = np.s_[by0-y:by1-y, bx0-x:bx1-x]
                values = np.where(labels[region] == label, vv[core][region], -np.inf)
                py, px = np.unravel_index(np.argmax(values), values.shape)
                components[next_id] = dict(count=area, row_sum=polygon.centroid.y * area,
                    col_sum=polygon.centroid.x * area, geometry=polygon,
                    vh_agreement=(vh_bright is None or
                                  bool(vh_bright[core][region][labels[region] == label].any())),
                    peak=float(peaks[label-1]),
                    brightest=(float(values[py, px]), -float(by0+py), -float(bx0+px)))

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
                first["brightest"] = max(first["brightest"], second["brightest"])
                first["vh_agreement"] |= second["vh_agreement"]
                first["geometry"] = first["geometry"].union(second["geometry"])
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
    return merge_candidates(result, settings), counts
