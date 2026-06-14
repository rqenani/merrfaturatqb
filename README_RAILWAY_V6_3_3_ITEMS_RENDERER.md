# V6.3.3 — Items Renderer si Excel

Ky version ruan V6.3 Report Hub si bazë dhe rregullon pamjen e faturës.

## Ndryshime

- Fatura vizuale nuk shfaq më një rresht të vetëm gjenerik.
- Kur importi ka artikuj/FIC, ruhen artikujt e faturës brenda `raw_json` si `Artikuj_Render`.
- Invoices/Bills dhe Print/PDF shfaqin tabelë artikujsh me:
  - Përshkrimi
  - Kodi
  - Njësia matëse
  - Sasia
  - Çmimi pa TVSH
  - Vlera pa TVSH
  - TVSH
  - Vlera me TVSH
- Nëse nuk janë marrë detajet e artikujve, sistemi mban fallback me një rresht përmbledhës.
- Nuk ndryshon logjika e raporteve Excel; ato mbeten si më parë.

## Shënim praktik

Për faturat masive përdoret XML-first pa FIC për shpejtësi. Kur do pamje fature me artikuj, aktivizo artikuj/FIC ose importo XML/Excel që përmban artikujt.
