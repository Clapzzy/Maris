"""Bounded synthetic memory probe; launched in a fresh, single-threaded process."""
import json
import resource
import sys

# A whole-band regression fails by allocation, without risking the host session.
resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))

import numpy as np
import rasterio

from maris.cfar import tiled_candidates
from maris.detect import load_config


class ProceduralRaster:
    width, height = 3073, 2049  # 35 default-size tiles, including partial edges.

    def __init__(self, sea=False):
        self.sea = sea
        self.reads = 0
        self.largest = 0

    def read(self, band, *, window):
        assert band in ((1,) if self.sea else (1, 2))
        self.reads += 1
        self.largest = max(self.largest, window.width, window.height)
        y = np.arange(window.row_off, window.row_off + window.height)[:, None]
        x = np.arange(window.col_off, window.col_off + window.width)[None, :]
        values = np.ones((int(window.height), int(window.width)),
                         dtype="uint8" if self.sea else "float32")
        if not self.sea:
            # Hand-specified lines: 523 px horizontal, 523 px vertical, 5 diagonal.
            ship = (((y == 511) & (x >= 508) & (x <= 1030))
                    | ((x == 1535) & (y >= 508) & (y <= 1030))
                    | ((x-y == 512) & (y >= 1534) & (y <= 1538)))
            values[ship] = 100
        return values / 10 if band == 2 else values


settings = load_config()["detect"]
power, mask = ProceduralRaster(), ProceduralRaster(sea=True)
with rasterio.Env(GDAL_CACHEMAX=settings["gdal_cache_mb"] * 1024**2):
    detections, counts = tiled_candidates(power, mask, settings)
assert [item["pixel_count"] for item in detections] == [523, 523, 5]
assert [(item["pixel_row"], item["pixel_col"]) for item in detections] == [
    (511, 769), (769, 1535), (1536, 2048)]
assert counts == dict(sea_pixels=power.width*power.height,
                      valid_sea_pixels=power.width*power.height,
                      candidate_guards=dict(before=3, removed_by_vv_peak_floor=0,
                                            removed_by_vh_cfar=0, after=3))
assert power.reads == 70 and mask.reads == 35
assert power.largest <= settings["tile_size_px"] + 2*settings["background_radius_px"]
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
peak_mib = peak / (1024**2 if sys.platform == "darwin" else 1024)
assert peak_mib < 3 * 1024
print(json.dumps(dict(peak_memory_mib=peak_mib, count=len(detections),
                      windows=mask.reads, power_band_reads=power.reads,
                      largest_read_px=power.largest)))
