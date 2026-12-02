"""Validate CSV schemas and train the three tabular prediction artifacts."""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_absolute_percentage_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
MODEL_DIR = ROOT / "models"

SCHEMAS = {
    "agmarknet_prices.csv": {"date", "state", "district", "market", "crop_type", "modal_price", "arrivals_tonnes"},
    "crop_economics_des.csv": {"year", "state", "crop", "season", "total_cost_inr_acre", "yield_qtl_acre"},
    "yield_profit_data.csv": {"year", "state", "crop", "season", "soil_type", "area_acres", "yield_qtl_acre", "market_price_inr_qtl", "cost_inr_acre", "net_profit_inr"},
}
TARGET_CROPS = {"Mustard", "Soybean", "Groundnut", "Sesame", "Sunflower", "Linseed"}


def _normalise_heading(value: str) -> str:
    """Make government-export headings comparable without case sensitivity."""
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _normalise_agmarknet(frame: pd.DataFrame) -> pd.DataFrame:
    """Map real Agmarknet export columns onto the training schema."""
    aliases = {
        "commodity": "crop_type",
        "crop_type": "crop_type",
        "district_name": "district",
        "district": "district",
        "state": "state",
        "market_name": "market",
        "market": "market",
        "modal_price": "modal_price",
        "price_date": "date",
        "date": "date",
        "arrival_tonnes": "arrivals_tonnes",
        "arrivals_tonnes": "arrivals_tonnes",
    }
    renamed = {}
    claimed = set(frame.columns)
    for column in frame.columns:
        target = aliases.get(_normalise_heading(column))
        if target and (target not in claimed or column == target):
            renamed[column] = target
            claimed.add(target)
    frame = frame.rename(columns=renamed).copy()

    if "arrivals_tonnes" not in frame:
        frame["arrivals_tonnes"] = 50.0
    else:
        arrivals = pd.to_numeric(frame["arrivals_tonnes"], errors="coerce")
        median = arrivals.median()
        frame["arrivals_tonnes"] = arrivals.fillna(float(median) if pd.notna(median) else 50.0)

    if "modal_price" in frame:
        frame["modal_price"] = pd.to_numeric(
            frame["modal_price"].astype(str).str.replace(",", "", regex=False),
            errors="coerce",
        )
    return frame


def _read(name: str) -> pd.DataFrame:
    path = DATA_DIR / name
    frame = pd.read_csv(path, low_memory=False)
    if name == "agmarknet_prices.csv":
        frame = _normalise_agmarknet(frame)
    missing = SCHEMAS[name] - set(frame.columns)
    if missing:
        raise ValueError(f"{name} missing required columns: {sorted(missing)}")
    if len(frame) < 30:
        raise ValueError(f"{name} needs at least 30 rows; found {len(frame)}")
    return frame.dropna(subset=list(SCHEMAS[name])).copy()


def _sources(frame: pd.DataFrame) -> list[str]:
    return sorted(frame["data_source"].astype(str).unique()) if "data_source" in frame else ["UNSPECIFIED"]


def _assert_real(frame: pd.DataFrame, name: str, crop_column: str) -> None:
    sources = _sources(frame)
    if sources and all(source.strip().upper() == "MOCK" for source in sources):
        raise ValueError(f"{name} contains only MOCK rows; prepare official data before training")
    available = set(frame[crop_column].dropna().astype(str).str.title())
    missing = sorted(TARGET_CROPS - available)
    if missing:
        raise ValueError(f"{name} is missing TelhanSathi oilseeds: {missing}. Available crops: {sorted(available)}")


def _year_split(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    years = sorted(pd.to_numeric(frame["year"], errors="coerce").dropna().astype(int).unique())
    if len(years) >= 3:
        validation_year_count = max(1, int(np.ceil(len(years) * 0.2)))
        validation_years = set(years[-validation_year_count:])
        training = frame[~frame["year"].astype(int).isin(validation_years)]
        validation = frame[frame["year"].astype(int).isin(validation_years)]
        if len(training) >= 20 and len(validation) >= 5:
            return training, validation, f"latest_year_holdout:{','.join(map(str, sorted(validation_years)))}"
    training, validation = train_test_split(frame, test_size=0.2, random_state=42)
    return training, validation, "seeded_random_80_20"


def _pipeline(categorical: list[str], numeric: list[str]) -> Pipeline:
    transformer = ColumnTransformer([
        ("categorical", OneHotEncoder(handle_unknown="ignore", sparse_output=True), categorical),
        ("numeric", "passthrough", numeric),
    ])
    # Constrained hyperparameters prevent CPU hanging on large CSVs
    model = RandomForestRegressor(
        n_estimators=50,
        max_depth=12,
        min_samples_leaf=2,
        random_state=42,
        n_jobs=-1,
    )
    return Pipeline([("features", transformer), ("model", model)])


def _save(name: str, pipeline: Pipeline, features: list[str], target: str, metrics: dict, training_rows: int, data_sources: list[str]) -> None:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({
        "pipeline": pipeline, "features": features, "target": target,
        "metrics": metrics, "training_rows": training_rows, "data_sources": data_sources,
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }, MODEL_DIR / name)


def train_market(require_real_data: bool = False) -> dict:
    frame = _read("agmarknet_prices.csv")
    if require_real_data:
        _assert_real(frame, "agmarknet_prices.csv", "crop_type")

    frame["commodity"] = frame["crop_type"]
    frame["date"] = pd.to_datetime(frame["date"], format="mixed", errors="coerce")
    frame = frame.dropna(subset=["date", "modal_price"])
    frame = frame.sort_values("date")
    frame["date_ordinal"] = frame["date"].map(pd.Timestamp.toordinal)
    frame["month"] = frame["date"].dt.month

    features = ["state", "district", "market", "commodity", "date_ordinal", "month", "arrivals_tonnes"]
    cut = max(1, int(len(frame) * 0.8))
    train, validation = frame.iloc[:cut], frame.iloc[cut:]

    pipeline = _pipeline(features[:4], features[4:])
    pipeline.fit(train[features], train["modal_price"])
    prediction = pipeline.predict(validation[features])

    metrics = {
        "mae_inr_qtl": round(mean_absolute_error(validation["modal_price"], prediction), 2),
        "mape_percent": round(mean_absolute_percentage_error(validation["modal_price"], prediction) * 100, 2),
        "training_rows": len(train), "validation_rows": len(validation), "split": "chronological_80_20",
        "date_min": frame["date"].min().date().isoformat(), "date_max": frame["date"].max().date().isoformat(),
        "states": int(frame["state"].nunique()), "crops": sorted(frame["crop_type"].unique()),
    }
    pipeline.fit(frame[features], frame["modal_price"])
    sources = _sources(frame)
    _save("market_price_forecaster.pkl", pipeline, features, "modal_price", metrics, len(frame), sources)
    return metrics


def train_economics(require_real_data: bool = False) -> dict:
    frame = _read("crop_economics_des.csv")
    if require_real_data:
        _assert_real(frame, "crop_economics_des.csv", "crop")
    categorical = ["state", "crop", "season"]
    if "soil_type" in frame and frame["soil_type"].notna().any():
        frame["soil_type"] = frame["soil_type"].fillna("Unknown")
        categorical.append("soil_type")
    numeric = ["year"]
    for optional in ["rainfall_mm", "irrigations"]:
        if optional in frame and frame[optional].notna().any():
            frame[optional] = pd.to_numeric(frame[optional], errors="coerce").fillna(frame[optional].median())
            numeric.append(optional)
    features = categorical + numeric
    train, validation, split_name = _year_split(frame)
    pipeline = _pipeline(categorical, numeric)
    targets = ["yield_qtl_acre", "total_cost_inr_acre"]
    pipeline.fit(train[features], train[targets])
    prediction = pipeline.predict(validation[features])
    metrics = {
        "yield_mae_qtl_acre": round(mean_absolute_error(validation[targets[0]], prediction[:, 0]), 3),
        "cost_mae_inr_acre": round(mean_absolute_error(validation[targets[1]], prediction[:, 1]), 2),
        "yield_r2": round(r2_score(validation[targets[0]], prediction[:, 0]), 3),
        "training_rows": len(train), "validation_rows": len(validation), "split": split_name,
        "years": sorted(frame["year"].astype(int).unique().tolist()), "states": int(frame["state"].nunique()),
        "crops": sorted(frame["crop"].unique()), "features": features,
    }
    pipeline.fit(frame[features], frame[targets])
    sources = _sources(frame)
    _save("crop_economics_model.pkl", pipeline, features, ",".join(targets), metrics, len(frame), sources)
    return metrics


def train_profit(require_real_data: bool = False) -> dict:
    frame = _read("yield_profit_data.csv")
    if require_real_data:
        _assert_real(frame, "yield_profit_data.csv", "crop")
    categorical = ["state", "crop", "season", "soil_type"]
    numeric = ["year", "area_acres", "yield_qtl_acre", "market_price_inr_qtl", "cost_inr_acre"]
    features = categorical + numeric
    train, validation, split_name = _year_split(frame)
    pipeline = _pipeline(categorical, numeric)
    pipeline.fit(train[features], train["net_profit_inr"])
    prediction = pipeline.predict(validation[features])
    metrics = {
        "mae_inr": round(mean_absolute_error(validation["net_profit_inr"], prediction), 2),
        "r2": round(r2_score(validation["net_profit_inr"], prediction), 3),
        "training_rows": len(train), "validation_rows": len(validation), "split": split_name,
        "years": sorted(frame["year"].astype(int).unique().tolist()), "states": int(frame["state"].nunique()),
        "crops": sorted(frame["crop"].unique()),
    }
    pipeline.fit(frame[features], frame["net_profit_inr"])
    sources = _sources(frame)
    _save("profit_simulator_model.pkl", pipeline, features, "net_profit_inr", metrics, len(frame), sources)
    return metrics


def train_all(require_real_data: bool = False) -> dict:
    report = {
        "market_price": train_market(require_real_data),
        "crop_economics": train_economics(require_real_data),
        "profit": train_profit(require_real_data),
    }
    (MODEL_DIR / "training_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require-real-data", action="store_true",
        help="Reject MOCK data and datasets missing any supported TelhanSathi oilseed",
    )
    args = parser.parse_args()
    print(json.dumps(train_all(args.require_real_data), indent=2))