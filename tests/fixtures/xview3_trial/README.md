Hand calculations: powers 1e-4, 1e-3, 1e-2, 1 give -40, -30,
-20, 0 dB, hence (dB+40)/15 gives 0, 2/3, 4/3, 8/3.
Zero, negative, NaN and infinity are invalid. Both bands must be valid
at an accepted centre. The scene name is the task's Burgas product.

Raster fixture: 32x80, tiles32/overlap16 => columns 0,16,32,48.
Sea ends at column48. Bright pixels (row12,col20) and (row20,col36)
each occur in two tiles: four candidates reduce to two. Geographic grid
origin (28E,44N), spacing0.0001 degrees gives first centre
(28+(20+.5)*.0001, 44-(12+.5)*.0001) = (28.00205,43.99875).

Comparison uses the same raster with 0.001 degree pixels. Shoreline is
longitude28.002E. AIS rows 1–3 are over1km offshore and inside sea;
row4 is <1km offshore, row5 is land, row6 is outside sea, row7 outside
the raster. xView3 hits AIS1/2; CFAR hits AIS1. Hence eligible3,
recalls2/3 and1/3; ships >=50m are AIS1/3, both recalls1/2.
One-to-one detector intersection1, xView3-only1, CFAR-only0.
Three crop examples (both, xView3-only, AIS-missed) leave21 empty slots.

Task 039: normalization.json adds hand-computed -60, -30, -20, 0 and
+20 dB cases, explicit exclusions and optional [-40,0] dB clipping.
noise_quality.json follows 004's per-band noise_assessment schema. Its
native measurement bounds deliberately differ from the output raster grid:
the inference policy rejects a known incomplete raster instead of masking
the wrong pixels. Unknown historical metadata is reported as unknown.
