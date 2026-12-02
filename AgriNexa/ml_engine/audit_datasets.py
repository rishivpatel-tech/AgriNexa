"""Audit ML inputs and report whether they are ready for real-data training."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
TARGET_CROPS = {"Mustard", "Soybean", "Groundnut", "Sesame", "Sunflower", "Linseed"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _tabular(path: Path, crop_column: str) -> dict:
    if not path.exists():
        return {"status": "missing", "path": str(path)}
    frame = pd.read_csv(path, low_memory=False)
    sources = sorted(frame.get("data_source", pd.Series(["UNSPECIFIED"])).dropna().astype(str).unique())
    crops = sorted(frame[crop_column].dropna().astype(str).unique()) if crop_column in frame else []
    missing_crops = sorted(TARGET_CROPS - set(crops))
    real_source = bool(sources) and not all(source.upper() == "MOCK" for source in sources)
    return {
        "status": "ready" if len(frame) >= 30 and real_source and not missing_crops else "not_real_ready",
        "rows": len(frame), "columns": list(frame.columns), "sources": sources, "crops": crops,
        "missing_target_crops": missing_crops,
    }


def _vision() -> dict:
    root = DATA_DIR / "leaf_disease"
    if not root.exists():
        return {"status": "missing", "path": str(root)}
    images = [path for path in root.rglob("*") if path.suffix.lower() in IMAGE_EXTENSIONS]
    class_counts: Counter[str] = Counter()
    hashes: Counter[str] = Counter()
    for path in images:
        relative = path.relative_to(root)
        parts = relative.parts
        class_name = parts[1] if parts and parts[0].lower() in {"train", "val", "validation", "test"} and len(parts) > 1 else parts[0]
        class_counts[class_name] += 1
        with path.open("rb") as handle:
            hashes[hashlib.sha256(handle.read()).hexdigest()] += 1
    return {
        "status": "ready" if len(class_counts) >= 2 and len(images) >= 100 else "not_ready",
        "images": len(images), "classes": dict(sorted(class_counts.items())),
        "exact_duplicate_images": sum(count - 1 for count in hashes.values() if count > 1),
    }


def main() -> None:
    market_path = DATA_DIR / "agmarknet_prices.csv"
    market_crop_column = "crop_type"
    if market_path.exists():
        headings = pd.read_csv(market_path, nrows=0).columns
        market_crop_column = "crop_type" if "crop_type" in headings else "Commodity"
    report = {
        "market_prices": _tabular(market_path, market_crop_column),
        "crop_economics": _tabular(DATA_DIR / "crop_economics_des.csv", "crop"),
        "profit_simulator": _tabular(DATA_DIR / "yield_profit_data.csv", "crop"),
        "field_inspection": _vision(),
    }
    destination = ROOT / "models" / "dataset_audit.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
