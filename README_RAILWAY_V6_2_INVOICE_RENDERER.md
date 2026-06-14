# Qenani Fiscal Accounting Hub V6.2 — Invoice Renderer

Ky version shton fazën 1 të ëndrrës së programit: faturat e importuara nga XML/SelfCare shfaqen si dokumente vizuale **Invoices** dhe **Bills**, pa krijuar faturë të re, pa nënshkrim dhe pa dërgim në Tatime.

## Çfarë shton

- Çdo faturë në listën `Invoices` ose `Bills` hapet si dokument i bukur.
- Buton `Hap / Printo / PDF`.
- Endpoint i ri: `/api/invoices/{invoice_id}/print`.
- Shfaq shitësin, blerësin, NIPT-et, nr. faturës, datën, FIC, IIC, monedhën, kursin dhe periudhën e shërbimit.
- Shfaq totalet: pa TVSH, TVSH, totali ALL, dhe totali në monedhë kur ka EUR/USD.
- Nuk prek motorin e V6.1 për timeout-safe, XML-first, raportet Excel dhe background jobs.

## E rëndësishme

Ky nuk është program fiskal që lëshon fatura. Është renderer/arkiv:

- Nuk nënshkruan faturë.
- Nuk dërgon në Fiskalizim.
- Nuk krijon FIC të ri.
- Vetëm rindërton pamjen e faturës nga XML/raporti i importuar.

## Përdorimi

1. Importo faturat nga SelfCare ose XML/ZIP.
2. Shko te `Shitje / Invoices` ose `Blerje / Bills`.
3. Kliko faturën.
4. Shfaqet pamja e faturës.
5. Kliko `Hap / Printo / PDF` për printim ose PDF nga browseri.
