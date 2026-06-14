# Railway Super V2 - Fix Healthcheck

Ky version rregullon healthcheck/startup ne Railway:

- Python 3.12 slim per stabilitet me wheels
- Docker CMD ne format exec/shell te sigurte
- Healthcheck me timeout 600s
- `/api/health` nuk e rrezon aplikacionin nese volume po inicializohet

## Variables ne Railway
Vendos keto ne Service > Variables:

APP_ADMIN_TOKEN=qenani-faturat-2026-token-privat
APP_SECRET_KEY=KjJ5HVPHYRxQEOiSHJIulySz52QhJS5Hwf4rlIhqeo8=
DATA_DIR=/data
EXPORT_DIR=/data/exports
SOAP_READ_TIMEOUT=900
SOAP_MAIN_RETRIES=2
SOAP_DETAIL_READ_TIMEOUT=2400
SOAP_DETAIL_RETRIES=2
SOAP_RETRY_SLEEP=3

## Volume
Krijo Railway Volume dhe mount path: /data

## Healthcheck
Path: /api/health
