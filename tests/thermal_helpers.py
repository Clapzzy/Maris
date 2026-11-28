"""Tiny synthetic constellr products (64 x 64 px, UTM 35N) shared by the thermal tests.

Layout, hand-designed so every expected value can be worked out on paper:
- sea 288.15 K everywhere; land = columns 0-7 (static mask 0) at 280 K;
- hot cluster +2.00 K at (30,50), (31,50), (30,51);
- single hot pixel +1.50 K at (50,40);
- near-coast hot pixel +3.00 K at (10,20)  -> inside the 900 m coast buffer;
- cloudy hot pixel +3.00 K at (55,55)      -> cloud mask 1;
- warm patch +1.50 K over rows 18-27, cols 40-49 (100 px) -> larger than max_cluster_px;
- nodata block rows 60-63, cols 60-63; cast-shadow band is nodata (night).
"""

from pathlib import Path

import numpy as np
from pyproj import Transformer
import rasterio
from rasterio.transform import from_origin

SIZE = 64
ORIGIN = (605100.0, 4808220.0)
PIXEL = 30.0
CRS = "EPSG:32635"
TRANSFORM = from_origin(*ORIGIN, PIXEL, PIXEL)
SEA_CK = 28815
TO_WGS = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)


def pixel_xy(row, col):
    """Pixel-centre UTM coordinates, by hand: origin + (index + 0.5) * 30 m."""
    return ORIGIN[0] + (col + 0.5) * PIXEL, ORIGIN[1] - (row + 0.5) * PIXEL


def lonlat(row, col, east_m=0.0):
    x, y = pixel_xy(row, col)
    return TO_WGS.transform(x + east_m, y)


def arrays():
    lst = np.full((SIZE, SIZE), SEA_CK, np.uint16)
    mask = np.zeros((4, SIZE, SIZE), np.uint8)
    mask[1] = 255                       # cast shadow undefined at night
    mask[2] = 1
    mask[3] = 1
    lst[:, :8] = 28000
    mask[2:, :, :8] = 0
    for row, col in ((30, 50), (31, 50), (30, 51)):
        lst[row, col] = SEA_CK + 200
    lst[50, 40] = SEA_CK + 150
    lst[10, 20] = SEA_CK + 300
    lst[55, 55] = SEA_CK + 300
    mask[0, 55, 55] = 1
    lst[18:28, 40:50] = SEA_CK + 150
    lst[60:, 60:] = 65535
    mask[:, 60:, 60:] = 255
    return lst, mask


def write_product(directory, lst=None, mask=None, layout="hackathon"):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    default_lst, default_mask = arrays()
    lst = default_lst if lst is None else lst
    mask = default_mask if mask is None else mask
    names = (("lst.tiff", "scl_mask_30m.tiff") if layout == "hackathon" else
             (f"{directory.name}_LST.tiff", f"{directory.name}_SCL_MASK_30M.tiff"))
    common = dict(driver="GTiff", width=SIZE, height=SIZE, crs=CRS, transform=TRANSFORM)
    with rasterio.open(directory / names[0], "w", count=1, dtype="uint16", nodata=65535, **common) as target:
        target.write(lst, 1)
    with rasterio.open(directory / names[1], "w", count=4, dtype="uint8", nodata=255, **common) as target:
        target.write(mask)
    return directory
