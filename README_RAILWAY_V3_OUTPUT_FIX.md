# SelfCare Faturat Railway Super V3 - Output Fix

Ky version rregullon eksportin e blerjeve/artikujve:

- kolonat nuk dalin më alfabetikisht pa rregull;
- `Artikull@...` bëhet `Artikull_...` dhe shtohen kolona të qarta si `Data_Fatures`, `Nr_Fatures`, `Shitesi_NIPT`, `Bleresi_NIPT`, `Artikulli`, `Sasia`, `Vlera_pa_TVSH`, `TVSH`, `Vlera_me_TVSH`;
- fshihen rreshtat teknikë bosh me 0/0/20/0/0 që vinin nga disa përgjigje blerjesh;
- rreshtat renditen sipas datës, numrit të faturës, FIC dhe numrit të artikullit;
- Excel komplet ka edhe fletën `Totale` për kontroll të shpejtë.

## Railway
Ngarko këtë version në GitHub dhe Railway bën redeploy automatik.
Variables mbeten të njëjtat:

APP_ADMIN_TOKEN=...
APP_SECRET_KEY=...
DATA_DIR=/data
EXPORT_DIR=/data/exports
SOAP_READ_TIMEOUT=900
SOAP_MAIN_RETRIES=2
SOAP_DETAIL_READ_TIMEOUT=2400
SOAP_DETAIL_RETRIES=2
SOAP_RETRY_SLEEP=3

Volume: `/data`
