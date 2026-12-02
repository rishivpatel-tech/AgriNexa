"""Generate deterministic mock data with real-world-compatible CSV schemas.

Every generated row is marked ``MOCK``.  The files are useful for integration
testing only; replace them with verified Agmarknet/DES/field-survey exports before
reporting real-world model accuracy.
"""
from __future__ import annotations

import argparse
import csv
import math
import random
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"

CROPS = {
    "Mustard": (5650, 11.5, 18500),
    "Soybean": (4892, 9.8, 19600),
    "Groundnut": (6783, 13.2, 27200),
    "Sesame": (9267, 4.2, 14800),
    "Sunflower": (7280, 8.5, 18800),
    "Linseed": (5600, 6.5, 13300),
}
MARKETS = {
    "Indore APMC": ("Madhya Pradesh", "Indore", 1.01),
    "Jaipur APMC": ("Rajasthan", "Jaipur", 1.02),
    "Rajkot APMC": ("Gujarat", "Rajkot", 1.025),
    "Akola APMC": ("Maharashtra", "Akola", 1.00),
    "Delhi Najafgarh": ("Delhi", "Delhi", 1.04),
}
SOILS = {"Black": 1.06, "Loamy": 1.03, "Clay": 0.98, "Sandy": 0.91}


def _write(path: Path, rows: list[dict], overwrite: bool) -> None:
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} already exists; pass --overwrite to replace mock data")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def generate(overwrite: bool = False) -> dict[str, int]:
    rng = random.Random(1604)
    price_rows = []
    for year in range(2021, 2027):
        for month in range(1, 13):
            month_index = (year - 2021) * 12 + month - 1
            for crop, (msp, _, _) in CROPS.items():
                for market, (state, district, factor) in MARKETS.items():
                    seasonal = 1 + 0.045 * math.sin(2 * math.pi * (month - 1) / 12 + len(crop))
                    modal = msp * factor * (0.88 + month_index * 0.0021) * seasonal * (1 + rng.gauss(0, 0.012))
                    spread = modal * rng.uniform(0.025, 0.055)
                    price_rows.append({
                        "date": f"{year:04d}-{month:02d}-01", "state": state,
                        "district": district, "market": market, "commodity": crop,
                        "variety": "FAQ", "min_price": round(modal - spread, 2),
                        "max_price": round(modal + spread, 2), "modal_price": round(modal, 2),
                        "arrivals_tonnes": round(rng.uniform(25, 800), 2),
                        "data_source": "MOCK",
                    })

    economics_rows = []
    profit_rows = []
    seasons = ("Kharif", "Rabi", "Summer")
    for crop, (msp, base_yield, base_cost) in CROPS.items():
        for state, _, _ in MARKETS.values():
            for soil, soil_factor in SOILS.items():
                for year in range(2021, 2027):
                    rainfall = rng.uniform(350, 1050)
                    irrigations = rng.randint(0, 4)
                    rainfall_factor = 1 - min(abs(rainfall - 650) / 1800, 0.22)
                    yield_qtl = base_yield * soil_factor * rainfall_factor * (1 + irrigations * 0.025) * (1 + rng.gauss(0, 0.035))
                    seed = base_cost * rng.uniform(0.05, 0.12)
                    fertilizer = base_cost * rng.uniform(0.13, 0.21)
                    labour = base_cost * rng.uniform(0.34, 0.47)
                    irrigation_cost = base_cost * (0.04 + irrigations * 0.025)
                    protection = base_cost * rng.uniform(0.07, 0.13)
                    other = base_cost * rng.uniform(0.06, 0.12)
                    total_cost = seed + fertilizer + labour + irrigation_cost + protection + other
                    economics_rows.append({
                        "year": year, "state": state, "crop": crop,
                        "season": seasons[(year + len(crop)) % len(seasons)], "soil_type": soil,
                        "rainfall_mm": round(rainfall, 2), "irrigations": irrigations,
                        "seed_cost_inr_acre": round(seed, 2), "fertilizer_cost_inr_acre": round(fertilizer, 2),
                        "labour_cost_inr_acre": round(labour, 2), "irrigation_cost_inr_acre": round(irrigation_cost, 2),
                        "plant_protection_cost_inr_acre": round(protection, 2), "other_cost_inr_acre": round(other, 2),
                        "total_cost_inr_acre": round(total_cost, 2), "yield_qtl_acre": round(yield_qtl, 3),
                        "data_source": "MOCK",
                    })
                    area = rng.uniform(0.5, 12)
                    market_price = msp * rng.uniform(0.92, 1.18)
                    revenue = area * yield_qtl * market_price
                    total_farm_cost = area * total_cost
                    profit_rows.append({
                        "year": year, "state": state, "crop": crop,
                        "season": seasons[(year + len(crop)) % len(seasons)], "soil_type": soil,
                        "area_acres": round(area, 3), "yield_qtl_acre": round(yield_qtl, 3),
                        "market_price_inr_qtl": round(market_price, 2),
                        "cost_inr_acre": round(total_cost, 2), "gross_revenue_inr": round(revenue, 2),
                        "net_profit_inr": round(revenue - total_farm_cost, 2), "data_source": "MOCK",
                    })

    _write(DATA_DIR / "agmarknet_prices.csv", price_rows, overwrite)
    _write(DATA_DIR / "crop_economics_des.csv", economics_rows, overwrite)
    _write(DATA_DIR / "yield_profit_data.csv", profit_rows, overwrite)
    return {
        "agmarknet_prices.csv": len(price_rows),
        "crop_economics_des.csv": len(economics_rows),
        "yield_profit_data.csv": len(profit_rows),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    print(generate(overwrite=args.overwrite))
