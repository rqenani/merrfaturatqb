# V5.13 — Massive XML-first + Magic UI

Ky version rregullon rastet me volum të madh faturash.

## Ndryshimet kryesore

- Nuk kufizohet më te 50 FIC/detaje. Default është 0 = pa limit, por FIC duhet aktivizuar vetëm kur duhen artikujt.
- Për volum masiv punon XML-first:
  1. merr XML-të nga Tatimet me faqe `Page=1,2,3...`,
  2. i ruan si ZIP raw XML,
  3. pastaj i parse-on lokalisht në Excel.
- Shton background job që UI të mos bjerë me `Përgjigje jo JSON` kur Railway kthen timeout/HTML.
- Shton parser të veçantë XML/ZIP: mund të ngarkosh XML më vonë dhe ta kthesh në Excel pa thirrur Tatimet.
- UI u riformatua në stil premium / command center.

## Si përdoret për 1000/10000 fatura

- Zgjidh ndërmarrjen.
- Vendos periudhën.
- Lëri `XML-first masiv` aktiv.
- Mos aktivizo `Me artikuj/FIC` për volum masiv.
- Kliko `Nis eksportin masiv`.

Programi jep:
- Excel kryesor
- XML përgjigje
- ZIP XML faqe
- CSV/Excel përmbledhje

## Kur përdoret FIC/artikuj

Vetëm kur duhen artikujt e faturave. Për 10,000 fatura kjo mund të zgjasë shumë, sepse kërkon një thirrje të dytë për çdo FIC.
