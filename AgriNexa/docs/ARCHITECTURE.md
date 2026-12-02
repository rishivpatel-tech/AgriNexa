# Telhan Sathi architecture

## Purpose and users

Telhan Sathi gives oilseed farmers one workflow from field setup through sale and rewards. Farmers use mobile-first Hindi, English and regional-language screens. Buyers use the procurement console to discover lots and bid. Government and APMC officers use the admin console to verify participants, operate schemes, manage notifications and inspect adoption data.

The product addresses opaque price discovery, scattered advisories, delayed scheme discovery, fragmented market access and weak field visibility. Auctions, crop economics, scheme matching, IoT telemetry and rewards form one connected loop.

## Runtime map

```text
Browser / installable PWA
  |-- Jinja pages + responsive CSS
  |-- REST/fetch APIs
  `-- Socket.IO bidding events
              |
Gunicorn gthread worker / Flask-SocketIO
              |
Flask app
  |-- farmer auth + onboarding
  |-- buyer auth + auction marketplace
  |-- admin governance
  |-- weather + market intelligence
  |-- crop economics + profit simulation
  |-- schemes + rewards + notifications
  |-- Telhan Sahayak advisory
  `-- IoT ingestion + field dashboard
              |
Flask-SQLAlchemy ORM -------- device telemetry JSON buffer
  |                              |
SQLite (local demo)          ESP32 authenticated push
PostgreSQL (production)
```

## Produce lifecycle

1. A farmer signs in with a time-limited OTP and completes the guided profile.
2. Land, crop, soil, water and location data provide context for advisories and schemes.
3. IoT readings and weather data support crop monitoring and risk alerts.
4. Crop economics estimates cost, yield, target price, revenue and projected profit.
5. The farmer publishes a produce lot with quantity, quality, base price and closing time.
6. Authenticated buyers bid; Socket.IO rooms update participants in real time.
7. The farmer accepts a bid or counter-offers; the auction record preserves its outcome.
8. Eligible actions and completed sales add reward ledger entries for store redemption.

## Trust boundaries

- Farmer, buyer and admin sessions have separate guards.
- Notification detail records are scoped to the signed-in farmer.
- Local development can create the first admin for a judge demo. Production requires `ADMIN_BOOTSTRAP_TOKEN` for the first account; later accounts require an admin session.
- Database initialization, notification dispatch, IoT reset and manual coin grants require privileged authorization.
- Production cookies use HTTPS, secrets must be supplied by environment, cross-origin access is allowlisted and common security headers are applied.
- ESP32 ingestion requires `X-IoT-Key` in production.
- OTP values are visible only when the explicit local demo switch is enabled.

## Availability and deployment

The local demo uses SQLite and the built-in Socket.IO runner. Render uses one Gunicorn process with multiple gthread threads so HTTP and WebSocket/long-poll clients share auction state. PostgreSQL is selected through `DATABASE_URL`; `/ping` is the health check. Schema changes should use Flask-Migrate for production upgrades.

The service worker caches the design system, logo and dashboard announcements. Navigations remain network-first so authenticated content is not treated as permanent offline data.
