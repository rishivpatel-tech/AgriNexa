"""Normalize real public datasets into TelhanSathi's isolated ML schemas."""
from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
TARGET_CROPS = ("Mustard", "Soybean", "Groundnut", "Sesame", "Sunflower", "Linseed")


def _heading(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _rename(frame: pd.DataFrame, aliases: dict[str, str]) -> pd.DataFrame:
    changes: dict[str, str] = {}
    claimed = set(frame.columns)
    for column in frame.columns:
        target = aliases.get(_heading(column))
        if target and (target not in claimed or column == target):
            changes[column] = target
            claimed.add(target)
    return frame.rename(columns=changes)


def _read_table(path: Path) -> list[pd.DataFrame]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return [pd.read_csv(path, low_memory=False)]
    if suffix in {".xlsx", ".xls"}:
        sheets = pd.read_excel(path, sheet_name=None)
        return [frame for frame in sheets.values() if not frame.empty]
    return []


def _files(inputs: list[Path]) -> list[Path]:
    found: list[Path] = []
    for item in inputs:
        if item.is_dir():
            found.extend(path for path in item.rglob("*") if path.suffix.lower() in {".csv", ".xlsx", ".xls"})
        elif item.is_file():
            found.append(item)
    return sorted(set(path.resolve() for path in found))


def _canonical_crop(value: object) -> str | None:
    name = re.sub(r"[^a-z]+", " ", str(value).lower()).strip()
    if "soyabean" in name or "soybean" in name:
        return "Soybean"
    if "mustard" in name or "rape seed" in name or "rapeseed" in name or name == "sarson":
        return "Mustard"
    if "groundnut" in name or "ground nut" in name:
        return "Groundnut"
    if "sesam" in name or name in {"til", "gingelly"}:
        return "Sesame"
    if "sunflower" in name:
        return "Sunflower"
    if "linseed" in name or "flaxseed" in name:
        return "Linseed"
    return None


def _backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = DATA_DIR / "backups" / f"{path.stem}_{stamp}{path.suffix}"
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup)
    return backup


def prepare_market(inputs: list[Path], output: Path) -> dict:
    aliases = {
        "state": "state", "district": "district", "district_name": "district",
        "market": "market", "market_name": "market", "commodity": "crop_type",
        "crop": "crop_type", "crop_type": "crop_type", "modal_price": "modal_price",
        "price_date": "date", "arrival_date": "date", "date": "date",
        "arrival_tonnes": "arrivals_tonnes", "arrivals_tonnes": "arrivals_tonnes",
    }
    frames: list[pd.DataFrame] = []
    source_files = _files(inputs)
    for path in source_files:
        for frame in _read_table(path):
            frame = _rename(frame, aliases)
            required = {"date", "state", "district", "market", "crop_type", "modal_price"}
            if not required.issubset(frame.columns):
                continue
            if "arrivals_tonnes" not in frame:
                frame["arrivals_tonnes"] = 50.0
            frame["source_file"] = path.name
            frames.append(frame)
    if not frames:
        raise ValueError("No input sheet contains the required Agmarknet columns")

    result = pd.concat(frames, ignore_index=True)
    result["crop_type"] = result["crop_type"].map(_canonical_crop)
    result["date"] = pd.to_datetime(result["date"], dayfirst=True, errors="coerce")
    result["modal_price"] = pd.to_numeric(
        result["modal_price"].astype(str).str.replace(",", "", regex=False), errors="coerce"
    )
    result["arrivals_tonnes"] = pd.to_numeric(result["arrivals_tonnes"], errors="coerce")
    arrival_median = result["arrivals_tonnes"].median()
    result["arrivals_tonnes"] = result["arrivals_tonnes"].fillna(
        float(arrival_median) if pd.notna(arrival_median) else 50.0
    )
    text_columns = ["state", "district", "market"]
    for column in text_columns:
        result[column] = result[column].astype("string").str.strip()
    before_clean = len(result)
    result = result.dropna(subset=["date", "state", "district", "market", "crop_type", "modal_price"])
    result = result[(result["modal_price"] > 0) & result["state"].ne("") & result["market"].ne("")]
    result["date"] = result["date"].dt.strftime("%Y-%m-%d")
    result["data_source"] = "AGMARKNET_OGD"
    columns = ["date", "state", "district", "market", "crop_type", "modal_price", "arrivals_tonnes", "data_source", "source_file"]
    result = result[columns].drop_duplicates(
        subset=["date", "state", "district", "market", "crop_type", "modal_price"]
    ).sort_values(["date", "state", "district", "market", "crop_type"])
    if result.empty:
        available = sorted(set(pd.concat(frames, ignore_index=True)["crop_type"].dropna().astype(str)))
        raise ValueError(f"Inputs contain no supported oilseed rows. Found commodities: {available[:30]}")
    missing_crops = sorted(set(TARGET_CROPS) - set(result["crop_type"]))
    backup = _backup(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)
    report = {
        "dataset": "market_prices", "rows": len(result), "rows_rejected": before_clean - len(result),
        "states": int(result["state"].nunique()), "markets": int(result["market"].nunique()),
        "crops": sorted(result["crop_type"].unique()), "missing_target_crops": missing_crops,
        "date_min": result["date"].min(), "date_max": result["date"].max(),
        "source_files": [str(path) for path in source_files], "backup": str(backup) if backup else None,
        "output": str(output),
    }
    output.with_suffix(".quality.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def prepare_economics(inputs: list[Path], output: Path) -> dict:
    aliases = {
        "year": "year", "crop_year": "year", "state": "state", "state_name": "state",
        "crop": "crop", "commodity": "crop", "season": "season", "yield_qtl_acre": "yield_qtl_acre",
        "yield_quintal_acre": "yield_qtl_acre", "yield_kg_ha": "yield_kg_ha", "yield_kg_hectare": "yield_kg_ha",
        "yield_qtl_ha": "yield_qtl_ha", "yield_quintal_ha": "yield_qtl_ha",
        "yield_quintals_ha": "yield_qtl_ha", "yield_quintal_hectare": "yield_qtl_ha",
        "total_cost_inr_acre": "total_cost_inr_acre",
        "cost_inr_acre": "total_cost_inr_acre", "total_cost_rs_ha": "total_cost_rs_ha",
        "total_cost_rs_hectare": "total_cost_rs_ha", "cost_of_cultivation_rs_ha": "total_cost_rs_ha",
        "cost_c2_rs_ha": "total_cost_rs_ha", "cost_c2_rs_hectare": "total_cost_rs_ha",
        "cost_c2": "total_cost_rs_ha",
        "rainfall_mm": "rainfall_mm", "irrigations": "irrigations", "soil_type": "soil_type",
    }
    frames: list[pd.DataFrame] = []
    source_files = _files(inputs)
    for path in source_files:
        for frame in _read_table(path):
            frame = _rename(frame, aliases)
            if not {"year", "state", "crop"}.issubset(frame.columns):
                continue
            if "yield_qtl_acre" not in frame and "yield_kg_ha" in frame:
                frame["yield_qtl_acre"] = pd.to_numeric(frame["yield_kg_ha"], errors="coerce") * 0.00404685642
            if "yield_qtl_acre" not in frame and "yield_qtl_ha" in frame:
                frame["yield_qtl_acre"] = pd.to_numeric(frame["yield_qtl_ha"], errors="coerce") * 0.404685642
            if "total_cost_inr_acre" not in frame and "total_cost_rs_ha" in frame:
                frame["total_cost_inr_acre"] = pd.to_numeric(frame["total_cost_rs_ha"], errors="coerce") * 0.404685642
            if not {"yield_qtl_acre", "total_cost_inr_acre"}.issubset(frame.columns):
                continue
            frame["source_file"] = path.name
            frames.append(frame)
    if not frames:
        raise ValueError(
            "No usable economics table found. Each clean export needs year, state, crop, yield and total cost. "
            "Yield may be kg/ha; cost may be Rs/ha."
        )
    result = pd.concat(frames, ignore_index=True)
    result["crop"] = result["crop"].map(_canonical_crop)
    result["year"] = pd.to_numeric(result["year"].astype(str).str.extract(r"(\d{4})", expand=False), errors="coerce")
    for column in ["yield_qtl_acre", "total_cost_inr_acre"]:
        result[column] = pd.to_numeric(result[column], errors="coerce")
    for column, default in {"season": "Unknown", "soil_type": "Unknown", "rainfall_mm": np.nan, "irrigations": np.nan}.items():
        if column not in result:
            result[column] = default
    result = result.dropna(subset=["year", "state", "crop", "yield_qtl_acre", "total_cost_inr_acre"])
    result = result[(result["yield_qtl_acre"] > 0) & (result["total_cost_inr_acre"] > 0)]
    result["year"] = result["year"].astype(int)
    result["data_source"] = "DES_OFFICIAL"
    columns = ["year", "state", "crop", "season", "soil_type", "rainfall_mm", "irrigations", "total_cost_inr_acre", "yield_qtl_acre", "data_source", "source_file"]
    result = result[columns].drop_duplicates().sort_values(["year", "state", "crop"])
    if result.empty:
        raise ValueError("Economics inputs contain no supported oilseed rows after validation")
    backup = _backup(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)
    report = {
        "dataset": "crop_economics", "rows": len(result), "states": int(result["state"].nunique()),
        "crops": sorted(result["crop"].unique()), "years": sorted(result["year"].unique().tolist()),
        "source_files": [str(path) for path in source_files], "backup": str(backup) if backup else None,
        "output": str(output),
    }
    output.with_suffix(".quality.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def build_profit(market_path: Path, economics_path: Path, output: Path) -> dict:
    market = pd.read_csv(market_path)
    economics = pd.read_csv(economics_path)
    market["date"] = pd.to_datetime(market["date"], errors="coerce")
    market["year"] = market["date"].dt.year
    market["state_key"] = market["state"].astype(str).str.casefold().str.strip()
    market["crop_key"] = market["crop_type"].astype(str).str.casefold().str.strip()
    prices = market.groupby(["year", "state_key", "crop_key"], as_index=False)["modal_price"].median()
    economics["state_key"] = economics["state"].astype(str).str.casefold().str.strip()
    economics["crop_key"] = economics["crop"].astype(str).str.casefold().str.strip()
    merged = economics.merge(prices, on=["year", "state_key", "crop_key"], how="inner")
    if merged.empty:
        raise ValueError("No matching year/state/crop combinations between market and economics data")
    areas = pd.DataFrame({"area_acres": [0.5, 1.0, 2.0, 5.0, 10.0, 25.0]})
    merged["join_key"] = 1
    areas["join_key"] = 1
    result = merged.merge(areas, on="join_key").drop(columns=["join_key", "state_key", "crop_key"])
    result = result.rename(columns={"modal_price": "market_price_inr_qtl", "total_cost_inr_acre": "cost_inr_acre"})
    result["gross_revenue_inr"] = result["area_acres"] * result["yield_qtl_acre"] * result["market_price_inr_qtl"]
    result["net_profit_inr"] = result["gross_revenue_inr"] - result["area_acres"] * result["cost_inr_acre"]
    result["data_source"] = "DERIVED_FROM_AGMARKNET_AND_DES"
    columns = ["year", "state", "crop", "season", "soil_type", "area_acres", "yield_qtl_acre", "market_price_inr_qtl", "cost_inr_acre", "gross_revenue_inr", "net_profit_inr", "data_source"]
    result = result[columns].drop_duplicates().sort_values(["year", "state", "crop", "area_acres"])
    backup = _backup(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)
    report = {
        "dataset": "profit_simulator", "rows": len(result), "matched_economics_rows": len(merged),
        "states": int(result["state"].nunique()), "crops": sorted(result["crop"].unique()),
        "formula": "area_acres * (yield_qtl_acre * market_price_inr_qtl - cost_inr_acre)",
        "backup": str(backup) if backup else None, "output": str(output),
    }
    output.with_suffix(".quality.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    market = subparsers.add_parser("market", help="Combine and normalize Agmarknet CSV/XLSX exports")
    market.add_argument("inputs", nargs="+", type=Path)
    market.add_argument("--output", type=Path, default=DATA_DIR / "agmarknet_prices.csv")
    economics = subparsers.add_parser("economics", help="Combine normalized official DES cost/yield exports")
    economics.add_argument("inputs", nargs="+", type=Path)
    economics.add_argument("--output", type=Path, default=DATA_DIR / "crop_economics_des.csv")
    profit = subparsers.add_parser("profit", help="Build profit rows from real market and economics inputs")
    profit.add_argument("--market", type=Path, default=DATA_DIR / "agmarknet_prices.csv")
    profit.add_argument("--economics", type=Path, default=DATA_DIR / "crop_economics_des.csv")
    profit.add_argument("--output", type=Path, default=DATA_DIR / "yield_profit_data.csv")
    args = parser.parse_args()

    if args.command == "market":
        report = prepare_market(args.inputs, args.output)
    elif args.command == "economics":
        report = prepare_economics(args.inputs, args.output)
    else:
        report = build_profit(args.market, args.economics, args.output)
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
