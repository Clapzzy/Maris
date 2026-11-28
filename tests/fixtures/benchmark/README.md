The fixture describes a 12×16 WGS84 xView3 validation scene generated in a temporary
folder by tests. No radar data is checked in. Hand expectations: 10^(-10/10)=0.1,
10^(-20/10)=0.01; 192 pixels minus 12 land pixels minus one missing VV pixel leaves
179 sea pixels. Pixel (row=2,col=2) is centred at (29.00025,42.99975).
HIGH/MEDIUM vessels score as ships; the non-vessel and LOW rows are neutral.

scoring.json is an independent hand-counted assignment. Six labels are separated
by about 813 m (well beyond the 50 m gate). Two ships are detected, two missed,
two detections are false alarms, and two detections match neutral labels. Thus
precision=recall=F1=1/2. Deliberately incorrect detected lengths on matched ships
verify that label lengths take priority. Shore boundaries 2 and 20 km belong to
the middle bin; matching precedes both stratifications.
