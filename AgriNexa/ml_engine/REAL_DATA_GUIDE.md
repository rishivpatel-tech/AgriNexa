# TelhanSathi real-data training

This workflow changes only files under `ml_engine/`. It does not read, migrate,
or modify `instance/telhan_sathi.db`, Flask routes, authentication, or templates.

## 1. Install the training dependencies

Run these commands from the TelhanSathi folder in PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install pandas numpy scikit-learn joblib openpyxl pillow requests
```

Install vision dependencies only when the leaf-image folders are ready:

```powershell
python -m pip install torch torchvision
```

## 2. Market prices: Agmarknet

Official sources:

- Current daily API and CSV: https://www.data.gov.in/resource/current-daily-price-various-commodities-various-markets-mandi
- Historical variety-wise export: https://www.data.gov.in/resource/variety-wise-daily-market-prices-data-commodity

For the maximum useful dataset, export all states, all districts, all markets,
and the longest date range separately for Mustard, Soyabean, Groundnut,
Sesamum, Sunflower, and Linseed. Save every CSV in:

```text
ml_engine/data/raw/agmarknet/
```

The current-daily API cannot recreate years of history. Use it to add a new
snapshot regularly. Create a free data.gov.in API key, keep it out of source
code, and run:

```powershell
$env:DATA_GOV_IN_API_KEY = "paste-your-key-here"
python -m ml_engine.collect_agmarknet --maximum 0
```

Combine all downloaded and historical files. The command makes a timestamped
backup of the existing training CSV before replacing it:

```powershell
python -m ml_engine.prepare_real_data market ml_engine\data\raw\agmarknet
```

The importer maps official headings, keeps only supported oilseeds, removes
invalid and duplicate rows, and creates `agmarknet_prices.quality.json`.

## 3. Crop economics: DES cost and yield

Official sources:

- Cost of cultivation and production: https://desagri.gov.in/documents-reports/cost-of-cultivation-production-related-data/
- Area, production, and yield query: https://data.desagri.gov.in/website/apy-index-report-web
- Five-year oilseed estimates: https://desagri.gov.in/statistics-type/five-year-estimates/

Download every available year for the six supported oilseeds and save the CSV
or Excel exports in:

```text
ml_engine/data/raw/economics/
```

Each cleaned source table must identify `year`, `state`, `crop`, `season`,
yield, and total cost. Supported units are:

- `yield_qtl_acre`, or `yield_kg_ha`
- `total_cost_inr_acre`, or `total_cost_rs_ha` / `cost_c2_rs_ha`

Do not label APY-only data as crop economics because APY does not contain the
cost target. Run:

```powershell
python -m ml_engine.prepare_real_data economics ml_engine\data\raw\economics
```

The importer converts kg/ha to quintal/acre and Rs/ha to Rs/acre, retains the
raw files, and creates `crop_economics_des.quality.json`.

## 4. Profit simulator

Profit data must be derived from the real Agmarknet and DES tables so its
price, yield, and cost inputs have traceable sources:

```powershell
python -m ml_engine.prepare_real_data profit
```

The target is calculated as:

```text
net profit = area × (yield × market price - cost per acre)
```

The result is saved to `ml_engine/data/yield_profit_data.csv`, after backing up
the previous file.

## 5. Field inspection images

Recommended field-image sources:

- Groundnut, 10,361 images: https://data.mendeley.com/datasets/22p2vcbxfk/3
- SoyNet soybean, more than 9,000 field images: https://data.mendeley.com/datasets/w2r855hpx8/2
- MH-SoyaHealthVision, 5,680 images: https://data.mendeley.com/datasets/hkbgh5s3b7/1
- Soybean leaf dataset, 3,363 images: https://data.mendeley.com/datasets/bshkvgbzpt/1
- Sunflower field dataset, 1,053 original images: https://data.mendeley.com/datasets/c5mxmfmprt/1

Use original images, not the pre-augmented copies. Do not mix visually identical
duplicates across train, validation, and test. Arrange images as:

```text
ml_engine/data/leaf_disease/
├── train/
│   ├── Groundnut_Healthy/
│   ├── Groundnut_Early_Leaf_Spot/
│   └── ...
├── val/
│   └── same class folders
└── test/
    └── same class folders
```

If only class folders are supplied directly under `leaf_disease`, the trainer
creates a reproducible stratified 70/15/15 split. Train with transfer learning:

```powershell
python -m ml_engine.train_vision_model --epochs 20 --batch-size 16 --pretrained --workers 0
```

The report includes validation/test accuracy, macro F1, per-class recall, and a
confusion matrix. Macro F1 and per-class recall matter more than accuracy alone
when disease classes have different image counts.

## 6. Audit and train

Audit first:

```powershell
python -m ml_engine.audit_datasets
```

Train the three tabular models only after the audit shows official sources and
all six oilseeds:

```powershell
python -m ml_engine.train_tabular_models --require-real-data
```

Final reports:

```text
ml_engine/models/dataset_audit.json
ml_engine/models/training_report.json
ml_engine/models/vision_training_report.json
```

Start the application only after training finishes:

```powershell
python app.py
```
