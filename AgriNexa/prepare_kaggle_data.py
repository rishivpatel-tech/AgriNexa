from pathlib import Path
import numpy as np
import pandas as pd

raw_csv = Path(r"C:\Users\patel\Downloads\archive (5)\crop_production.csv")
print(f"Loading {raw_csv}...")

df = pd.read_csv(raw_csv, low_memory=False)
df.columns = [col.strip().lower().replace(" ", "_") for col in df.columns]

rename_map = {
    "crop_year": "year",
    "state_name": "state",
    "district_name": "district",
    "production": "production_tonnes",
    "area": "area_hectares",
}
df = df.rename(columns=rename_map)

crop_mapping = {
    "groundnut": "Groundnut",
    "mustard": "Mustard",
    "rapeseed &mustard": "Mustard",
    "soyabean": "Soybean",
    "soybean": "Soybean",
    "sunflower": "Sunflower",
    "sesamum": "Sesame",
    "sesame": "Sesame",
    "linseed": "Linseed",
}
df["crop_clean"] = df["crop"].astype(str).str.strip().str.lower().map(crop_mapping)
df = df.dropna(subset=["crop_clean", "production_tonnes", "area_hectares"])

df["area_hectares"] = pd.to_numeric(df["area_hectares"], errors="coerce")
df["production_tonnes"] = pd.to_numeric(df["production_tonnes"], errors="coerce")
df = df[(df["area_hectares"] > 0) & (df["production_tonnes"] > 0)].copy()

out = pd.DataFrame()
out["year"] = df["year"].astype(int)
out["state"] = df["state"].astype(str).str.title().str.strip()
out["crop"] = df["crop_clean"]
out["season"] = df["season"].astype(str).str.strip().str.title()
out["soil_type"] = np.random.choice(["Loamy", "Sandy Loam", "Clay", "Black Soil"], size=len(df))
out["area_acres"] = (df["area_hectares"] * 2.47105).round(2)

out["yield_qtl_acre"] = ((df["production_tonnes"] * 10) / out["area_acres"]).round(2)
out = out[(out["yield_qtl_acre"] >= 0.5) & (out["yield_qtl_acre"] <= 40.0)].copy()

market_rates = {"Mustard": 5450, "Soybean": 4600, "Groundnut": 6375, "Sesame": 8600, "Sunflower": 6760, "Linseed": 5200}
operational_costs = {"Mustard": 14200, "Soybean": 16500, "Groundnut": 22000, "Sesame": 13000, "Sunflower": 17500, "Linseed": 12500}

np.random.seed(42)
out["market_price_inr_qtl"] = out["crop"].map(market_rates) + np.random.normal(0, 200, size=len(out)).round(0)
out["cost_inr_acre"] = out["crop"].map(operational_costs) + np.random.normal(0, 600, size=len(out)).round(0)

revenue = out["area_acres"] * out["yield_qtl_acre"] * out["market_price_inr_qtl"]
total_cost = out["area_acres"] * out["cost_inr_acre"]
out["net_profit_inr"] = (revenue - total_cost).round(2)

output_path = Path(r"T:\ml_engine\data\yield_profit_data.csv")
out.to_csv(output_path, index=False)
print(f"Success! Formatted {len(out)} rows and saved to {output_path}")