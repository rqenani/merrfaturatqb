# V6.1 — Timeout Safe Reporting

Ky version është bërë për subjektet me volum të madh: 200, 1,000 ose 10,000+ fatura.

## Çfarë ndryshon

- Çdo import nga SelfCare nis si **background job**.
- Browseri/Railway nuk mbahet më pezull deri sa të mbarojë raporti.
- Endpoint-i i vjetër `/download-invoices` tani nis job, nuk bën më eksport sinkron.
- Statusi jepet me `/api/jobs/{job_id}` dhe UI e kontrollon automatikisht.
- XML merret faqe më faqe nga Tatimet.
- Default `Max faqe XML = 2000`.
- Timeout-et SOAP janë rritur:
  - `SOAP_READ_TIMEOUT = 300 sekonda`
  - `SOAP_DETAIL_READ_TIMEOUT = 420 sekonda`
  - `SOAP_MAIN_RETRIES = 2`
- Punon me 1 job aktiv si default (`JOB_WORKERS=1`) që të mos mbingarkohet serveri/Tatimet.

## Përdorimi i këshilluar për volum masiv

1. Zgjidh ndërmarrjen.
2. Import Center.
3. Zgjidh periudhën.
4. Lëre aktiv **XML-first masiv**.
5. Mos aktivizo FIC/artikuj në importin e parë.
6. Nis importin.
7. Merr raportin Excel dhe ZIP-in e XML-ve.

Artikujt/FIC duhen bërë në fazë të dytë për periudha më të vogla ose kur vërtet duhen, sepse çdo FIC është thirrje shtesë.

## Pse zgjidhet gabimi “Përgjigje jo JSON”

Ky gabim ndodhte kur request-i zgjaste shumë dhe Railway/browser kthente HTML/timeout në vend të JSON.
Tani request-i kthehet menjëherë me `job_id`; puna vazhdon në background dhe UI e lexon statusin me polling.
