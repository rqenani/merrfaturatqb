# Qenani Fiscal Report Hub V6.3.2 — Përshkrimi i faturës

Ky version ruan bazën V6.3 Report Hub + superuser control, por përmirëson pamjen e faturës.

## Çfarë ndryshon

- Hiqet teksti i thatë: `Faturë fiskale e importuar nga XML/SelfCare` si përshkrim fature.
- Renderer-i përdor përshkrim më njerëzor:
  - nëse ka artikuj/FIC: merr emrin/përshkrimin real të artikullit;
  - nëse ka disa artikuj: i bashkon shkurt në një përshkrim;
  - nëse ka `SupplyDateOrPeriod`: tregon shërbim/furnizim për atë periudhë;
  - nëse nuk ka artikuj: përdor përshkrim të pastër sipas shitësit/blerësit.

## E rëndësishme

Kjo nuk e bën më të rëndë programin. Për volum masiv, mund të vazhdojë XML-first pa artikuj/FIC.
Kur artikujt janë aktivizuar ose XML i ka brenda, përshkrimi del më i saktë.

## Shembuj

- `Shërbim / furnizim për periudhën 2025-02-01 – 2025-02-28`
- `Faturë blerje nga VODAFONE ALBANIA`
- `Internet / Telefoni / Shërbim mujor`

Login dhe kontrolli i user-ave mbeten si në V6.3.1:

- Rubin / owner krijon user-at.
- Çdo user ka limit ndërmarrjesh.
- Çdo user sheh vetëm ndërmarrjet e veta.
