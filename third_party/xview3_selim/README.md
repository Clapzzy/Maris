# xView3 second-place inference architecture

Source: https://github.com/selimsef/xview3_solution/blob/558c15a979f889851b86a797518268944866e820/zoo/unet.py
Apache-2.0; full licence included. No upstream NOTICE exists in the probed tree.
Only the model architecture is vendored. Training checkpoint loading/downloading
helpers were removed; pretrained defaults to false. Decoder/head parameter names
and the forward pass are unchanged. Maris supplies bounded tiling and postprocessing.
Weights remain in shared data; never downloaded automatically by inference.
The selected ResNet34 architecture is checked by strict state-dict loading against
timm 1.0.22 (upstream used 0.4.12, which predates our Python/PyTorch environment).
The public checkpoint contains eight extra parameters belonging to `object_mask`
and `conf_mask`, heads absent from the published forward pass. The adapter
explicitly drops just those eight keys, then strictly loads all remaining keys.
The old checkpoint's NumPy Float64 scalar metadata is allowed through the
restricted `weights_only=True` loader; unrestricted pickle loading is not used.
