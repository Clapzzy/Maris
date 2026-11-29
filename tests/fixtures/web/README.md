Hand-written presentation fixture. Two real ships (medium 3 points, low 0 points)
and a high-risk example (5 + 3 = 8 points). Real statistics exclude that example.
The card order is deliberately shuffled; expected rank is example, matched,
no-coverage. Distances of 1500 m and 500 m display as 1.5 km and 0.5 km.
Matched length 140.4 m rounds to 140 m. Missing values stay unavailable.
The tiny PNG used by tests is generated independently with Pillow.

The seven-step fixture includes two received AIS positions (one unknown course),
a real coverage value of 25%, configured 5 km close-contact / 2 km infrastructure
display thresholds and a high threshold of 6 points. One declared close pair
is 3 km apart; the third ship's nearest contact is 6 km away. These are display
fixture fields, independent of the drawing geometry. `map-fields.json` separately
checks geodesic calculations against the WGS84 equatorial distance for 0.01°.
`compare_designs.py` writes numerical differences and an HTML side-by-side review
for the seven 5C77 screenshots; real-data screenshots are never golden fixtures.
