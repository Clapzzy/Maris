`page1.json` and `page2.json` are unmodified public CDSE OData responses,
captured with two paced GETs to
https://catalogue.dataspace.copernicus.eu/odata/v1/Products.
The query uses Collection SENTINEL-1, exact StringAttribute productType
IW_GRDH_1S, ContentDate/Start >= 2024-11-20T00:00:00Z and
< 2024-11-30T00:00:00Z, AOI [27.4, 40.9, 41.8, 46.7],
$expand=Attributes, $orderby=ContentDate/Start asc, $top=1.
The saved nextLink records the full query. Tests stop after page 2 by removing
its nextLink from an in-memory copy; the real result set continues.

Hand expectations: both are S1A, descending, relative orbit 36 on 2024-11-20.
First: aec9f83c-cd56-4218-a85a-44da2b73bbd3, 04:13:16.548807 to
04:13:41.548590 UTC, product suffix 9023.SAFE. All its latitudes exceed
45.69, so it touches none of our three hotspots.
Second: 924ba317-6e07-4500-b754-b70526134b76, 04:13:41.550088 to
04:14:06.548374 UTC, product suffix 00DE.SAFE. Its southern edge crosses
the bg_ro_coast box; it intersects that hotspot alone.
Sofia is UTC+02 in November, so their list times start 06:13:16 and 06:13:41.
Historical data keep tests independent of future catalogue availability.

`geometry.json` is hand-drawn: the triangle occupies x+y <= 4, x,y >= 0;
the square has a square hole; islands are two disjoint unit squares. Tests
exercise enclosing/crossing/touching boxes, a bbox-only false positive,
and a box entirely inside the hole.

`ais.json` contains synthetic archive rows in task 001's actual table order.
The static message supplies the lower bound, exactly first scene start minus
30 minutes (03:43:16.548807 UTC). The position supplies the upper bound,
exactly first scene stop plus 30 minutes (04:43:41.548590 UTC). Thus the
first scene is covered, inclusively; the second is not, since it needs
04:44:06.548374 UTC. Gaps between messages are deliberately not assessed:
the task defines coverage only from archive min and max times.
