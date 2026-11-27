"""Canonical Sentinel-1 product identity and safe migration of legacy run paths."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
PRODUCT = re.compile(
    r"S1[ABCD]_[A-Z0-9]{2}_[A-Z0-9_]{4}_[0-2][AS][SD][HV]_"
    r"(\d{8}T\d{6})_(\d{8}T\d{6})_\d{6}_[0-9A-F]{6}_[0-9A-F]{4}"
)


def canonical(name):
    """Validate an official product name, returning the spelling without .SAFE."""
    if not isinstance(name, str):
        raise ValueError("scene must be an official Sentinel-1 product name")
    name = name.strip().removesuffix(".SAFE")
    match = PRODUCT.fullmatch(name)
    if match is None:
        raise ValueError("scene must be an official Sentinel-1 product name")
    start, stop = (_product_time(value) for value in match.groups())
    if start >= stop:
        raise ValueError("product acquisition interval is invalid")
    return name


def _product_time(value):
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)


def interval(name):
    return tuple(_product_time(value) for value in PRODUCT.fullmatch(canonical(name)).groups())


def acquisition_in_interval(value, name):
    acquired = datetime.fromisoformat(value)
    if acquired.tzinfo is None:
        raise ValueError("acquisition time must include a timezone")
    start, stop = interval(name)
    return start <= acquired.astimezone(timezone.utc) <= stop


def data_root():
    path = Path(os.environ.get("MARIS_DATA") or ROOT / "data")
    print(f"MARIS_DATA={path}", file=sys.stderr, flush=True)
    return path


def run_dir(name, data_dir=None):
    name = canonical(name)
    return (data_root() if data_dir is None else Path(data_dir)) / "runs" / name


def _check_merge(source, target):
    """Preflight every collision before any move in this migration."""
    if target.is_symlink():
        if target.resolve() != source.resolve():
            raise FileExistsError(f"refusing unrelated migration symlink: {target}")
    elif target.exists():
        if not source.is_dir() or not target.is_dir() or source.is_symlink():
            raise FileExistsError(f"refusing to overwrite migration collision: {target}")
        for child in source.iterdir():
            destination = target / child.name
            if destination.exists() or destination.is_symlink():
                # Nested symlinks are data too; never replace them.
                if destination.is_symlink() or child.is_symlink():
                    raise FileExistsError(f"refusing to overwrite migration collision: {destination}")
                _check_merge(child, destination)


def _move(source, target, reports):
    if target.is_symlink():
        target.unlink()  # Preflight proved this is only the alias for source.
    if not target.exists():
        source.rename(target)
        reports.append(f"Moved {source} -> {target}")
        return
    for child in sorted(source.iterdir()):
        _move(child, target / child.name, reports)
    source.rmdir()  # Only empty directories are removed.


def migrate(data_dir):
    runs = Path(data_dir) / "runs"
    plans = []
    if runs.exists():
        for source in sorted(runs.glob("*.SAFE")):
            if source.is_symlink() or not source.is_dir():
                raise ValueError(f"legacy run must be a real directory: {source}")
            target = run_dir(source.name, data_dir)
            if any(target == planned for _, planned in plans):
                raise FileExistsError(f"multiple legacy runs map to {target}")
            _check_merge(source, target)
            plans.append((source, target))
    reports = []
    for source, target in plans:
        _move(source, target, reports)
    return reports


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--migrate", action="store_true", required=True)
    parser.parse_args(argv)
    try:
        reports = migrate(data_root())
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("\n".join(reports) if reports else "No legacy .SAFE run directories to migrate")


if __name__ == "__main__":
    main()
