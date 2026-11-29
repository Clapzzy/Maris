"""Measure design differences and write a local side-by-side review artifact.

Real geometry and counts deliberately differ from mock frames. These are review
metrics, not a golden-image pass/fail threshold.
"""
import argparse
import html
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image

FRAMES = ["1-radar-scene.png", "2-radar-detections.png", "3-compare-ais.png",
          "4a-infrastructure-risk.png", "4b-infrastructure-risk.png",
          "5a-draft-review.png", "5b-draft-review.png"]


def compare(actual, design):
    with Image.open(actual) as source, Image.open(design) as target:
        if source.size != target.size:
            raise ValueError(f"Screenshot/design sizes disagree: {source.size} / {target.size}")
        actual_pixels = np.asarray(source.convert("RGB"), dtype=np.int16)
        design_pixels = np.asarray(target.convert("RGB"), dtype=np.int16)
        error = np.abs(actual_pixels - design_pixels)
        return {"size": list(source.size), "mean_absolute_rgb_error": round(float(error.mean()), 3),
                "changed_pixels_percent": round(float(np.any(error, axis=2).mean() * 100), 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    results, sections = [], []
    for step, frame in enumerate(FRAMES, 1):
        actual, design = args.output / f"5C77-step-{step}.png", root / "tasks/056-design" / frame
        metrics = compare(actual, design)
        results.append(dict(step=step, actual=str(actual), design=str(design), **metrics))
        relative = html.escape(os.path.relpath(design, args.output), quote=True)
        sections.append(f'<section><h2>Step {step}</h2><div><figure><figcaption>Founder design</figcaption>'
                        f'<img src="{relative}"></figure><figure><figcaption>Real 5C77 data</figcaption>'
                        f'<img src="{actual.name}"></figure></div><p>{html.escape(json.dumps(metrics))}</p></section>')
    (args.output / "visual-comparison.json").write_text(json.dumps(results, indent=2) + "\n")
    (args.output / "visual-comparison.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>056 design review</title>'
        '<style>body{font:16px sans-serif;margin:24px;color:#212121}section{margin-bottom:32px}'
        'section>div{display:flex;gap:12px}figure{margin:0;width:50%}img{width:100%;border:1px solid #b3b3b3}'
        'figcaption{margin-bottom:8px}p{font-size:12px}</style><h1>056 design review</h1>'
        '<p>Real scene counts, geography and evidence replace mock values. Metrics describe differences; '
        'they do not imply that the mock content should be copied.</p>' + ''.join(sections))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
