"""Collect every available record from the official data.gov.in Agmarknet API.

The API is a current-daily feed. Run this command regularly and retain the raw
snapshots to build history. Historical bulk CSV exports can be combined with
``prepare_real_data.py market``.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd


ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "data" / "raw" / "agmarknet"
RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"
API_URL = f"https://api.data.gov.in/resource/{RESOURCE_ID}"


def _request(params: dict[str, object], retries: int = 4) -> dict:
    url = f"{API_URL}?{urlencode(params)}"
    request = Request(url, headers={"User-Agent": "TelhanSathi-ML/1.0"})
    for attempt in range(retries):
        try:
            with urlopen(request, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError) as exc:
            if attempt == retries - 1:
                raise RuntimeError(f"Agmarknet API request failed: {exc}") from exc
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def collect(api_key: str, page_size: int, maximum: int | None, output: Path) -> dict:
    output.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    offset = 0
    total_available: int | None = None

    while maximum is None or len(rows) < maximum:
        limit = page_size if maximum is None else min(page_size, maximum - len(rows))
        payload = _request({
            "api-key": api_key,
            "format": "json",
            "offset": offset,
            "limit": limit,
        })
        if payload.get("error"):
            raise RuntimeError(f"Agmarknet API error: {payload['error']}")
        page = payload.get("records") or []
        if total_available is None:
            try:
                total_available = int(payload.get("total"))
            except (TypeError, ValueError):
                total_available = None
        if not page:
            break
        rows.extend(page)
        offset += len(page)
        print(f"Downloaded {len(rows):,} records", flush=True)
        if len(page) < limit or (total_available is not None and offset >= total_available):
            break

    frame = pd.DataFrame(rows)
    frame.to_csv(output, index=False)
    metadata = {
        "source": API_URL,
        "resource_id": RESOURCE_ID,
        "downloaded_on": date.today().isoformat(),
        "rows_saved": len(frame),
        "total_reported_by_api": total_available,
        "output": str(output),
    }
    output.with_suffix(".metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-key", default=os.environ.get("DATA_GOV_IN_API_KEY"))
    parser.add_argument("--page-size", type=int, default=1000)
    parser.add_argument("--maximum", type=int, default=0, help="0 downloads every API record")
    parser.add_argument(
        "--output",
        type=Path,
        default=RAW_DIR / f"agmarknet_snapshot_{date.today():%Y%m%d}.csv",
    )
    args = parser.parse_args()
    if not args.api_key:
        parser.error("Set DATA_GOV_IN_API_KEY or pass --api-key. Never commit the key to source control.")
    if not 1 <= args.page_size <= 10000:
        parser.error("--page-size must be between 1 and 10000")
    report = collect(args.api_key, args.page_size, None if args.maximum == 0 else args.maximum, args.output)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
