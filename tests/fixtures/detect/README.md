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

Gamma intensity threshold regression (gamma_tail.json) is hand-derived:
shape=1 has survival exp(-t/mean); shape=2 has survival
exp(-2*t/mean)*(1+2*t/mean). Choosing scaled threshold 12 yields exp(-12)
and 13*exp(-12). The four-look case uses exp(-14) times the cubic
survival polynomial, yielding 0.0004742485461287348 at mean+5*std:
about 474 times the new default PFA. No fitted detector outputs are used as
expected quantiles.
The configured PFA is a per-pixel plug-in model probability, not an empirical
scene precision claim: local fitting, heterogeneous clutter and correlation
can change the measured rate. Shape bounds are explicit configuration.

The weak-cluster test uses sea power 1 and a five-pixel power-3 cluster:
10*log10(3)=4.7712 dB, below the 12 dB peak floor. A separate three-pixel
power-100 ship has exactly 20 dB contrast and survives, even across seams;
a two-pixel power-100 target fails the area cut.

Quicklook expectations are also hand calculations: two-by-two linear averages
of .005/.015 and .05/.15 are .01 and .1, hence -20/-10 dB. On [-30,0] dB
these map to grayscale 85/170. A black prepared RGB must not black out the
VV dB quicklook. Chips retain their existing native prepared RGB contract.
