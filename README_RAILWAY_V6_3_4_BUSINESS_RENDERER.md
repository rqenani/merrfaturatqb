# V6.3.4 — Report Hub Business Renderer

Ky version mban bazën V6.3 Report Hub dhe shton:

- Fix për renderimin e faturave të blerjes:
  - Vlera pa TVSH merret nga `Fatura_TotPriceWoVAT` ose nga shuma e artikujve.
  - TVSH në rreshta merret nga TVSH e artikullit, jo nga TVSH totale e faturës.
  - Totali i faturës mbetet në kutinë e totalit.
- Artikujt në faturën vizuale dalin njësoj si në Excel:
  - Përshkrimi
  - Kodi
  - Njësia matëse
  - Sasia
  - Çmimi pa TVSH
  - Vlera pa TVSH
  - TVSH
  - Vlera me TVSH
- Printim / Ruaj PDF nga faqja e faturës.
- Panel më i plotë për user-at:
  - Shtim
  - Modifikim
  - Fshirje
  - Aktiv / Bllokuar
  - Limit ndërmarrjesh
  - Paketa trial / mujore / vjetore / custom
  - Afat abonimi
  - Shënime pakete

Railway:
- Ruaj Volume `/data`.
- Vendos vetëm `GOOGLE_CLIENT_ID` për Google Sign-In.
- Mos aktivizo self-signup nëse user-at duhet t’i kontrollojë Rubin.
