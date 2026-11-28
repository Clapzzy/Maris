Hand expectations: each scene has three boxes centred far more than 50 m apart.
Their long sides are approximately 11, 49 and 163 m at 43°N (111 km/degree
latitude; 81 km/degree longitude), so small, medium, large respectively.
CFAR matches small+medium, misses large, has one in-area false positive of
unknown length and one outside-area detection (excluded): TP=2 FP=1 FN=1.
xView3 matches small+large and misses medium: TP=2 FP=0 FN=1.
Duplicating a scene doubles counts, keeping rates unchanged. A scene containing
only the first ship and its matched detection adds one TP, distinguishing
micro metrics from averages of scene metrics. Empty returned areas are excluded
from evaluation by default. Tests translate the square 1° east to represent an
empty return: its detections must not add false positives or survey area.
Explicit `--allow-empty` selections restore survey area and count those detections
as false positives. Short area selectors apply across scenes; `SCENE_ID/a02`
selects one scene. Comma-separated selections leave other empty areas excluded.
WGS84 area of the 0.02° square is about 3.62 km²
(0.02*111.1 km north/south * 0.02*81.5 km east/west), a hand tolerance only.
Fixtures synthesize files in pytest temp directories; no radar data or models.
