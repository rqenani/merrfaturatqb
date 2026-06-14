# Qenani Fiscal Accounting Hub V6.0

Ky version e kthen projektin nga “SelfCare downloader” në një program kontabël multi-ndërmarrje.

## Çfarë ruhet nga V5.11 / V5.13
- Shitje / Blerje nga SelfCare
- XML-first për volum masiv
- Background job që shmang gabimin “Përgjigje jo JSON”
- Pa limit default te FIC/artikujt: `0 = pa limit`
- Monedha EUR/USD/ALL + kursi
- Totali në ALL dhe në monedhë origjinale
- SupplyDateOrPeriod / periudha e shërbimit
- Fatura korrigjuese/minus
- Raportet Excel/CSV/XML ZIP

## Çfarë shton V6.0
- UI i ri elitare, jo më pamje primitive teknike
- Pult kryesor si program financiar
- Multi-user: çdo user shikon vetëm ndërmarrjet e veta
- Multi-ndërmarrje me switch global
- 1 ndërmarrje = 1 profil + 1 certifikatë
- Certifikata shfaqet vetëm te Settings, jo në pult
- Faturat ruhen në databazë si dokumente:
  - Shitje / Invoices
  - Blerje / Bills
- Importet ruhen në historik
- XML/ZIP upload ruan fatura në program dhe krijon raporte
- Faturat hapen si kartë invoice/bill brenda panelit

## Hyrja
Default:
- username: `rubin`
- password: `uejsi2025`

## Si përdoret
1. Hyr në panel.
2. Shto ndërmarrje me NIPT + certifikatë.
3. Zgjidh ndërmarrjen nga switch-i sipër.
4. Shko te `Import Center`.
5. Për volum masiv përdor `XML-first masiv`.
6. Pas importit, faturat dalin te:
   - `Shitje / Invoices`
   - `Blerje / Bills`
7. Raportet Excel dalin te `Raportet`.

## Shënim për faturat masive
Për 1,000–10,000 fatura, mos përdor direkt FIC/artikuj në hapin e parë.
Merr XML summary, ruaje dhe parse-o. Artikujt/FIC përdoren vetëm kur duhen detaje të plota.
