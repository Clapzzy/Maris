`cases.json` is synthetic and contains no downloaded chips or Maris test labels.
The tests materialize its pixels under a temporary `train/` directory.

The 4×2 fixture has a centered 2×2 ship box: x=[1,3], y=[0,2]. Two
2×2 tiles clip this into boxes centered at (.75,.5) and (.25,.5), each
with normalized size (.5,1). Edge tiles pad with black without resizing.

Sigma0 samples have VV dB [-25,-20,-10,0]; fixed [-25,0] clipping and
rounding gives [0,51,153,255], calculated as (dB+25)*255/25.

Histogram matching uses a discrete inverse empirical CDF. The source has two
equally frequent levels, so quantiles are .5 and 1. The target histogram has
levels 10 (CDF .25), 20 (CDF .75), 30 (CDF 1); first target levels reaching
the source quantiles are 20 and 30. No histogram is derived from validation.

Fake trainer metrics (.625 mAP50, 3 epochs, 120 seconds) are explicit fixture
values. They test wiring/receipts, not a measured model result. The fake CUDA
adapter asserts a 7/8 allocator cap for an 8 GiB device and validation of
best.pt on split=val. No real torch/Ultralytics is imported by these tests.
