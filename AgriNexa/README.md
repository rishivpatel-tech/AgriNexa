# Telhan Sathi

Telhan Sathi is an SIH-ready oilseed ecosystem platform for farmers, buyers and government officers. It combines farmer onboarding, field monitoring, market prices, crop economics, a profit simulator, real-time auctions, scheme discovery, rewards, notifications and the Telhan Sahayak assistant.

Use Python 3.11. The pinned Google AI/protobuf stack is intentionally tested on 3.11; a Python 3.14 virtual environment will fail dependency resolution.

## Run locally on Windows

```powershell
cd "C:\Users\Patel Princy\Downloads\TelhanSathi-SIH2025-main\ORIGINAL-DUPLICATE-BACKUP\TelhanSathi"
Copy-Item .env.example .env -ErrorAction SilentlyContinue
.\venv\Scripts\python.exe app.py
```

Open <http://127.0.0.1:5000>. The local configuration shows the OTP on screen for a judge-friendly demo. Production never returns or renders the OTP.

For a clean environment:

```powershell
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe init_db.py
.\venv\Scripts\python.exe app.py
```

## Validation

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

Deployment configuration is provided in `render.yaml`. Configure `SECRET_KEY`, the production database, SMS credentials and device API key through environment variables.

See `docs/ARCHITECTURE.md` for system boundaries, data flow and demo coverage.
