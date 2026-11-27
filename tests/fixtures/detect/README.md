Synthetic data only; no training, labels or real radar imagery.

scene.json specifies seeded Gamma(shape=16, scale=0.01/16) sea clutter and five
straight, one-pixel-wide ships. The listed row/column is the centre pixel;
odd lengths 3, 5, 7, 9 imply 30, 50, 70, 90 m at nominal 10 m sampling.
The fifth ship lies in land columns >=160 and must be excluded. The first
ship tests image-edge ring statistics and zero-padded 64 x 64 chips.
Expected histogram uses [0,25,50,100,200,400,1000] metre edges, left-inclusive
and right-exclusive except the last bin, hence [0,1,3,0,0,0].

ring.json is hand arithmetic, not detector output: centre neighbours sum to
40, squares sum to 260, giving mean 5 and variance 260/8 - 25 = 7.5.
At the top-left corner neighbours are 2, 4, 100: sum=106, squares=10020,
variance=10020/3 - (106/3)^2 = 2091.5555555555557. Guard radius zero excludes
the central pixel. Missing/land/nonpositive/nonfinite samples are excluded.

Raster/PNG containers are generated in pytest temporary directories.
