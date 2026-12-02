"""Small WeatherKit REST client with no application or database dependencies."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import os

import requests

try:
    import jwt
except ImportError:  # The fallback provider remains available in minimal installs.
    jwt = None


WEATHERKIT_BASE_URL = "https://weatherkit.apple.com/api/v1/weather"


class WeatherKitUnavailable(RuntimeError):
    """Raised when WeatherKit credentials or data are unavailable."""


def _private_key_value(raw_value):
    if not raw_value:
        raise WeatherKitUnavailable("APPLE_PRIVATE_KEY is not configured")

    value = raw_value.strip().strip('"').strip("'")
    candidate = Path(value).expanduser()
    if "BEGIN PRIVATE KEY" not in value and candidate.is_file():
        return candidate.read_text(encoding="utf-8")
    return value.replace("\\n", "\n")


def weatherkit_credentials_available():
    return all(
        os.getenv(name)
        for name in ("APPLE_TEAM_ID", "APPLE_SERVICE_ID", "APPLE_KEY_ID", "APPLE_PRIVATE_KEY")
    )


def create_weatherkit_token(now=None):
    if jwt is None:
        raise WeatherKitUnavailable("PyJWT with ES256 support is not installed")
    team_id = os.getenv("APPLE_TEAM_ID")
    service_id = os.getenv("APPLE_SERVICE_ID")
    key_id = os.getenv("APPLE_KEY_ID")
    if not all((team_id, service_id, key_id)):
        raise WeatherKitUnavailable("Apple WeatherKit credentials are not configured")

    issued_at = now or datetime.now(timezone.utc)
    payload = {
        "iss": team_id,
        "iat": int(issued_at.timestamp()),
        "exp": int((issued_at + timedelta(hours=1)).timestamp()),
        "sub": service_id,
    }
    headers = {
        "alg": "ES256",
        "kid": key_id,
        "id": f"{team_id}.{service_id}",
    }
    try:
        return jwt.encode(
            payload,
            _private_key_value(os.getenv("APPLE_PRIVATE_KEY")),
            algorithm="ES256",
            headers=headers,
        )
    except Exception as error:
        raise WeatherKitUnavailable(f"Unable to sign WeatherKit token: {error}") from error


def _condition_summary(condition_code):
    value = str(condition_code or "").lower()
    if "thunder" in value:
        return "Thunderstorm"
    if any(word in value for word in ("rain", "drizzle", "sleet")):
        return "Rainy"
    if any(word in value for word in ("snow", "flurr")):
        return "Snowy"
    if any(word in value for word in ("fog", "haze", "smok")):
        return "Foggy"
    if any(word in value for word in ("partly", "mostlyclear")):
        return "Partly cloudy"
    if "clear" in value:
        return "Clear"
    if any(word in value for word in ("cloud", "overcast")):
        return "Overcast"
    return "Cloudy"


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def transform_weatherkit_response(payload):
    current_source = payload.get("currentWeather") or {}
    current_wind = current_source.get("wind") or {}
    current_code = current_source.get("conditionCode")
    humidity = _number(current_source.get("humidity"))
    if humidity <= 1:
        humidity *= 100

    current = {
        "temperature": round(_number(current_source.get("temperature")), 1),
        "apparent_temperature": round(_number(current_source.get("temperatureApparent")), 1),
        "humidity": round(humidity),
        "wind_kmh": round(_number(current_wind.get("speed")), 1),
        "precipitation_mm": round(_number(current_source.get("precipitationIntensity")), 1),
        "condition_code": current_code or "Cloudy",
        "summary": _condition_summary(current_code),
        "as_of": current_source.get("asOf"),
    }

    daily_source = (payload.get("forecastDaily") or {}).get("days") or []
    forecast = []
    for day in daily_source[:7]:
        wind = day.get("wind") or {}
        condition_code = day.get("conditionCode")
        forecast.append({
            "date": str(day.get("forecastStart") or day.get("date") or "")[:10],
            "summary": _condition_summary(condition_code),
            "temp_min": round(_number(day.get("temperatureMin"), 20), 1),
            "temp_max": round(_number(day.get("temperatureMax"), 30), 1),
            "precip_mm": round(_number(day.get("precipitationAmount")), 1),
            "precip_probability": round(_number(day.get("precipitationChance")) * 100),
            "wind_kmh": round(_number(wind.get("speed")), 1),
            "condition_code": condition_code or "Cloudy",
        })

    if not forecast:
        raise WeatherKitUnavailable("WeatherKit returned no daily forecast")

    metadata = payload.get("currentWeather", {}).get("metadata") or payload.get("forecastDaily", {}).get("metadata") or {}
    return {
        "current": current,
        "forecast": forecast,
        "provider": "Apple WeatherKit",
        "attribution_url": metadata.get("attributionURL"),
        "provider_logo": metadata.get("providerLogo"),
    }


def fetch_weatherkit(latitude, longitude, language="en", timezone_name="Asia/Kolkata", timeout=5):
    if not weatherkit_credentials_available():
        raise WeatherKitUnavailable("Apple WeatherKit credentials are not configured")

    url = f"{WEATHERKIT_BASE_URL}/{language}/{latitude}/{longitude}"
    try:
        response = requests.get(
            url,
            params={"dataSets": "currentWeather,forecastDaily", "timezone": timezone_name},
            headers={"Authorization": f"Bearer {create_weatherkit_token()}"},
            timeout=timeout,
        )
        response.raise_for_status()
        return transform_weatherkit_response(response.json())
    except requests.RequestException as error:
        raise WeatherKitUnavailable(f"WeatherKit request failed: {error}") from error
