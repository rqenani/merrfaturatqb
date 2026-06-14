# Qenani Fiscal Accounting Hub V6.3 — Google Sign-In / Multi-User SaaS

Ky version shton hyrje me Google dhe izolim real per cdo user.

## Cfare zgjidh

- Sign in with Google ne faqen e login-it.
- Cdo user qe hyn me Google ka `user_id` te vet.
- Cdo user sheh vetem ndermarrjet e veta.
- Cdo user ngarkon certifikatat e veta per cdo ndermarrje.
- Profilet/certifikatat e vjetra nuk humbasin; ato mbeten te Rubin/owner.
- User-at manuale ekzistojne ende, por rubrika User-at eshte vetem per owner/admin.
- Motori V6.2 mbetet: Invoices/Bills renderer, XML-first, background jobs, raporte Excel, monedha, kursi, SupplyDateOrPeriod.

## Railway Variables

Per Google Sign-In vendos:

```text
GOOGLE_CLIENT_ID=client_id_qe_merr_nga_Google_Cloud
```

Opsionale, per ta mbyllur vetem per email-e te caktuara:

```text
GOOGLE_ALLOW_ANY=false
GOOGLE_ALLOWED_EMAILS=rqenani@gmail.com,klient1@gmail.com,klient2@gmail.com
```

Shenim per V6.3.1: Google Sign-In tani eshte i kontrolluar. Default `GOOGLE_ALLOW_SELF_SIGNUP=false`, prandaj asnje Google account nuk krijohet vete pa e hapur me pare Rubin te rubrika User-at.

## Google Cloud setup

1. Google Cloud Console → APIs & Services → Credentials.
2. Create Credentials → OAuth client ID.
3. Application type: Web application.
4. Authorized JavaScript origins:
   - URL-ja e Railway, p.sh. `https://projekti.up.railway.app`
   - domaini yt nese e lidh me custom domain.
5. Kopjo Client ID dhe vendose ne Railway Variables si `GOOGLE_CLIENT_ID`.
6. Redeploy.

## Login ekzistues

Login manual mbetet:

```text
rubin / uejsi2025
```

Ky user eshte `owner` dhe ka akses te user-at.

## Siguria e certifikatave

Certifikatat ruhen sipas user-it/profilit. Nje user nuk sheh dot profilet e nje user-i tjeter sepse cdo endpoint filtron sipas `user_id`.
