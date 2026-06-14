# Qenani Fiscal Report Hub V6.3.1 — Super User Control

Ky version ruan filozofine e V6.3 Report Hub:

- XML-first per fatura masive
- Excel kontabel
- TVSH
- valutë/kurs këmbimi
- SupplyDateOrPeriod / periudha shërbimit
- raportet e V5.11/V5.13 nuk humbasin
- arkiva e faturave mbetet ne motor, pa e renduar UI-ne

## Ndryshimi kryesor

Google Sign-In nuk krijon më user-a pa fund.

Vetëm `rubin` / super user-i krijon ose aktivizon user-a të rinj nga rubrika **User-at**.

## Kontrolli i user-ave

Për çdo user, Rubin mund të vendosë:

- Email për Google Sign-In
- Username manual opsional
- Emër në panel
- Nr. maksimal ndërmarrjesh
- Status: Aktiv / Bllokuar
- Password manual opsional

## Kufiri i ndërmarrjeve

Shembuj:

- `max_profiles = 1` → user-i mban vetëm 1 ndërmarrje/certifikatë
- `max_profiles = 5` → user-i mban deri 5 ndërmarrje
- `max_profiles = 0` → pa limit, përdoret vetëm për owner/admin

Kur user-i arrin limitin, programi nuk e lejon të shtojë ndërmarrje të re.

## Google Variables në Railway

Vendos vetëm:

```text
GOOGLE_CLIENT_ID=client_id_qe_merr_nga_Google_Cloud
```

Mos vendos:

```text
GOOGLE_ALLOW_SELF_SIGNUP=true
```

Sepse default është `false`, pra hyrja me Google është e kontrolluar nga Rubin.

Opsionale, mund të përdorësh edhe whitelist global:

```text
GOOGLE_ALLOW_ANY=false
GOOGLE_ALLOWED_EMAILS=rqenani@gmail.com,klient1@gmail.com
```

Por nuk është e domosdoshme, sepse edhe pa whitelist user-i duhet të jetë krijuar nga Rubin.

## Owner

Login ekzistues mbetet:

```text
rubin / uejsi2025
```

Rubin ka `max_profiles = 0`, pra pa limit, dhe sheh rubrikën **User-at**.
