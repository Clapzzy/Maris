"""Download the pretrained xView3 weights listed in config.yaml and verify their SHA-256.

The six selimsef/xview3_solution checkpoints total about 1.7 GB, too large for Git, so they
are fetched from the upstream GitHub release instead.

Usage: python scripts/fetch_xview3_weights.py [--data data] [--only val_only_TimmUnet_resnet34_77_xview]
"""
import argparse
import hashlib
import shutil
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--only", action="append", help="download only this weight name (repeatable)")
    args = parser.parse_args()
    settings = yaml.safe_load((ROOT / "config.yaml").read_text())
    weights = settings["xview3_trial"]["ensemble_weights"]
    target = args.data / "models" / "xview3_trial"
    target.mkdir(parents=True, exist_ok=True)
    for weight in weights:
        if args.only and weight["name"] not in args.only:
            continue
        path = target / weight["name"]
        if path.is_file() and sha256(path) == weight["sha256"]:
            print(f"ok      {weight['name']}")
            continue
        partial = path.with_suffix(".part")
        print(f"fetch   {weight['name']} ({weight['size_bytes'] / 1e6:.0f} MB)")
        with urllib.request.urlopen(weight["url"], timeout=120) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out, 1 << 20)
        if sha256(partial) != weight["sha256"]:
            partial.unlink()
            raise SystemExit(f"SHA-256 mismatch for {weight['name']}")
        partial.replace(path)
        print(f"ok      {weight['name']}")


if __name__ == "__main__":
    main()
