"""Single fail-safe inference boundary for all ML-engine predictions.

Public functions never raise because of a missing/corrupt artifact.  Each result
states whether it came from a trained model or an explicit conservative fallback.
"""
from __future__ import annotations

import io
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import pandas as pd


ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "models"

FALLBACK_PRICES = {"Mustard": 5650.0, "Soybean": 4892.0, "Groundnut": 6783.0, "Sesame": 9267.0, "Sunflower": 7280.0, "Linseed": 5600.0}
FALLBACK_ECONOMICS = {"Mustard": (11.5, 18500), "Soybean": (9.8, 19600), "Groundnut": (13.2, 27200), "Sesame": (4.2, 14800), "Sunflower": (8.5, 18800), "Linseed": (6.5, 13300)}


@lru_cache(maxsize=8)
def _load_tabular(filename: str) -> dict:
    return joblib.load(MODEL_DIR / filename)


def _result(value: dict[str, Any], available: bool, model: str, warning: str | None = None) -> dict[str, Any]:
    return {**value, "model_available": available, "model": model, "warning": warning}


def predict_market_price(payload: dict[str, Any]) -> dict[str, Any]:
    crop = str(payload.get("commodity") or payload.get("crop") or "Mustard").title()
    when = pd.Timestamp(payload.get("date") or date.today())
    row = {
        "state": payload.get("state", "Madhya Pradesh"), "district": payload.get("district", "Indore"),
        "market": payload.get("market", "Indore APMC"), "commodity": crop,
        "date_ordinal": when.toordinal(), "month": when.month,
        "arrivals_tonnes": max(0.0, float(payload.get("arrivals_tonnes", 100))),
    }
    try:
        bundle = _load_tabular("market_price_forecaster.pkl")
        price = max(0.0, float(bundle["pipeline"].predict(pd.DataFrame([row]))[0]))
        return _result({"predicted_price_inr_qtl": round(price, 2), "training_data_sources": bundle.get("data_sources", ["UNSPECIFIED"])}, True, "market_price_forecaster.pkl")
    except Exception as exc:
        price = FALLBACK_PRICES.get(crop, 5000.0)
        return _result({"predicted_price_inr_qtl": price}, False, "fallback", str(exc))


def predict_crop_economics(payload: dict[str, Any]) -> dict[str, Any]:
    crop = str(payload.get("crop", "Mustard")).title()
    row = {
        "state": payload.get("state", "Madhya Pradesh"), "crop": crop,
        "season": payload.get("season", "Rabi"), "soil_type": payload.get("soil_type", "Loamy"),
        "year": int(payload.get("year", date.today().year)),
        "rainfall_mm": max(0.0, float(payload.get("rainfall_mm", 650))),
        "irrigations": max(0, int(payload.get("irrigations", 2))),
    }
    try:
        bundle = _load_tabular("crop_economics_model.pkl")
        yield_value, cost = bundle["pipeline"].predict(pd.DataFrame([row]))[0]
        return _result({"yield_qtl_acre": round(max(0.0, float(yield_value)), 2), "cost_inr_acre": round(max(0.0, float(cost)), 2), "training_data_sources": bundle.get("data_sources", ["UNSPECIFIED"])}, True, "crop_economics_model.pkl")
    except Exception as exc:
        yield_value, cost = FALLBACK_ECONOMICS.get(crop, (7.0, 18000.0))
        return _result({"yield_qtl_acre": yield_value, "cost_inr_acre": float(cost)}, False, "fallback", str(exc))


def predict_profit(payload: dict[str, Any]) -> dict[str, Any]:
    crop = str(payload.get("crop", "Mustard")).title()
    economics = predict_crop_economics(payload)
    market = predict_market_price({**payload, "commodity": crop})
    row = {
        "state": payload.get("state", "Madhya Pradesh"), "crop": crop,
        "season": payload.get("season", "Rabi"), "soil_type": payload.get("soil_type", "Loamy"),
        "year": int(payload.get("year", date.today().year)),
        "area_acres": max(0.1, float(payload.get("area_acres", 1))),
        "yield_qtl_acre": float(payload.get("yield_qtl_acre", economics["yield_qtl_acre"])),
        "market_price_inr_qtl": float(payload.get("market_price_inr_qtl", market["predicted_price_inr_qtl"])),
        "cost_inr_acre": float(payload.get("cost_inr_acre", economics["cost_inr_acre"])),
    }
    try:
        bundle = _load_tabular("profit_simulator_model.pkl")
        profit = float(bundle["pipeline"].predict(pd.DataFrame([row]))[0])
        return _result({"net_profit_inr": round(profit, 2), "training_data_sources": bundle.get("data_sources", ["UNSPECIFIED"])}, True, "profit_simulator_model.pkl")
    except Exception as exc:
        profit = row["area_acres"] * (row["yield_qtl_acre"] * row["market_price_inr_qtl"] - row["cost_inr_acre"])
        return _result({"net_profit_inr": round(profit, 2)}, False, "formula-fallback", str(exc))


def predict_leaf_disease(image: bytes | str | Path) -> dict[str, Any]:
    try:
        import torch
        from PIL import Image
        from torchvision import models, transforms

        checkpoint = torch.load(MODEL_DIR / "leaf_disease_mobilenet.pt", map_location="cpu", weights_only=True)
        classes = checkpoint["classes"]
        model = models.mobilenet_v3_small(weights=None)
        model.classifier[3] = torch.nn.Linear(model.classifier[3].in_features, len(classes))
        model.load_state_dict(checkpoint["state_dict"]); model.eval()
        source = io.BytesIO(image) if isinstance(image, bytes) else image
        decoded = Image.open(source).convert("RGB")
        transform = transforms.Compose([transforms.Resize((224, 224)), transforms.ToTensor(), transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])
        with torch.no_grad():
            probability = torch.softmax(model(transform(decoded).unsqueeze(0)), dim=1)[0]
        index = int(probability.argmax())
        return _result({"disease": classes[index], "confidence_pct": round(float(probability[index]) * 100, 2)}, True, "leaf_disease_mobilenet.pt")
    except Exception as exc:
        return _result({"disease": "Unknown - expert inspection required", "confidence_pct": 0.0}, False, "safe-fallback", str(exc))
