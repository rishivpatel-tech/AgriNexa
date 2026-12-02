from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from ml_engine.prepare_real_data import build_profit, prepare_economics, prepare_market


class RealDataPreparationTests(unittest.TestCase):
    def test_market_maps_official_columns_and_defaults_arrivals(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "official.csv"
            output = root / "prepared.csv"
            pd.DataFrame({
                "STATE": ["Gujarat", "Madhya Pradesh", "Gujarat"],
                "District Name": ["Rajkot", "Indore", "Ahmedabad"],
                "Market Name": ["Rajkot", "Indore", "Ahmedabad"],
                "Commodity": ["Ground Nut Seed", "Soyabean", "Potato"],
                "Modal_Price": [6500, 4700, 1200],
                "Price Date": ["10/09/2026", "09/09/2026", "10/09/2026"],
            }).to_csv(source, index=False)
            report = prepare_market([source], output)
            result = pd.read_csv(output)
            self.assertEqual(set(result["crop_type"]), {"Groundnut", "Soybean"})
            self.assertEqual(set(result["arrivals_tonnes"]), {50.0})
            self.assertEqual(report["rows"], 2)

    def test_economics_converts_hectare_units(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "des.csv"
            output = root / "prepared.csv"
            pd.DataFrame({
                "Crop Year": [2025], "State": ["Gujarat"], "Crop": ["Groundnut"],
                "Season": ["Kharif"], "Yield kg/ha": [2000], "Cost C2 Rs/ha": [50000],
            }).to_csv(source, index=False)
            prepare_economics([source], output)
            result = pd.read_csv(output)
            self.assertAlmostEqual(result.loc[0, "yield_qtl_acre"], 8.09371284)
            self.assertAlmostEqual(result.loc[0, "total_cost_inr_acre"], 20234.2821)

    def test_profit_uses_traceable_formula(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            market = root / "market.csv"
            economics = root / "economics.csv"
            output = root / "profit.csv"
            pd.DataFrame({
                "date": ["2025-09-01"], "state": ["Gujarat"], "district": ["Rajkot"],
                "market": ["Rajkot"], "crop_type": ["Groundnut"], "modal_price": [6000],
                "arrivals_tonnes": [50], "data_source": ["AGMARKNET_OGD"],
            }).to_csv(market, index=False)
            pd.DataFrame({
                "year": [2025], "state": ["Gujarat"], "crop": ["Groundnut"],
                "season": ["Kharif"], "soil_type": ["Unknown"],
                "total_cost_inr_acre": [20000], "yield_qtl_acre": [10],
                "data_source": ["DES_OFFICIAL"],
            }).to_csv(economics, index=False)
            report = build_profit(market, economics, output)
            result = pd.read_csv(output)
            one_acre = result[result["area_acres"] == 1.0].iloc[0]
            self.assertEqual(one_acre["net_profit_inr"], 40000)
            self.assertEqual(report["rows"], 6)


if __name__ == "__main__":
    unittest.main()
