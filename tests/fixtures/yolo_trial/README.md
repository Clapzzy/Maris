Hand calculation: 10 log10(0.0001, 0.01, 1, 10) = (-40,-20,0,10)
dB. Clip [-40,0], scale by 255/40 and round ties to even: 0,128,255,255.
Nonpositive and nonfinite samples are invalid black. No model or real scene data.
Later tests construct tiny rasters in temporary directories from these constants.

Inference raster: 16x40 pixels, 16px windows, 8px overlap: column offsets
0,8,16,24. Column 24 onward is land. Bright pixels (row6,col12) and
(row10,col20) each appear in two sea tiles: four boxes become two after NMS.
With upper-left (28,44), pixel spacing .0001 degree, pixel (row6,col12)
is centred at (28.00125,43.99935). Bboxes are three pixels on each side.

Comparison repeats that raster with .001 degree sampling. CFAR contains the
first YOLO target plus col27. Two extra legacy YOLO points are outside the
mask/raster. The sea mask rejects those and CFAR col27: YOLO=2, CFAR=1,
intersection=1, YOLO-only=1, CFAR-only=0. Land ends at longitude28.002.
AIS col20 and col32 pass the 1km offshore gate; the mask excludes col32.
Col0 is land, col5 nearshore, col100 outside the raster. The only eligible
AIS ship is length55m at col20: YOLO=1/1, CFAR=0/1, overall and large ships.
Two distinct crop examples remain. All exclusions are sampled in 1px windows.

Mixed-tile inference: fake boxes centred at local (4.5,6.5), (4.5,10.5),
(12.5,10.5) in tiles starting at col0,8,16. Mask excludes global pixel
(row6,col12) and col24 onward. Centre filtering plus NMS leaves five points:
(row6,col4), (row10,col4), (row10,col12), (row10,col20), (row6,col20).

Tagged band fixture adds VH power 10**(-8/10) at (row6,col12); other VH
pixels remain .001 (-30 dB). VH [-32,-8] maps that target to 255 and the
background to round(2/24*255)=21. Only that ship is found, versus two in VV.
Float64 powers .0001,.01,1 give -40,-20,0 dB; clipped VH gray is 0,128,255.
Existing untagged artifacts are sentinel bytes and must remain identical.
