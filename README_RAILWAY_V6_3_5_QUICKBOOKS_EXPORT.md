# V6.3.5 Report Hub — QuickBooks Export

Ky version ruan V6.3 Report Hub si bazë dhe shton eksport të posaçëm për QuickBooks Online.

## Çfarë shton

- Raport i ri te **Raportet > QuickBooks Export**.
- Eksport për **Shitje / Invoices** në format CSV/XLSX.
- Eksport për **Blerje / Bills** në format CSV/XLSX.
- Eksport ZIP kur zgjidhet **Shitje + Blerje**.
- Kolona kontrolli për FIC/IIC, NIPT, monedhë, kurs dhe periudhë shërbimi.
- Faturat negative/korrigjuese nuk futen në QuickBooks native import sepse QuickBooks nuk i pranon si negative charges/credit notes në këtë rrjedhë; ato mbeten te raportet tona normale.

## Kolonat për Invoices

- Invoice number
- Customer
- Invoice date
- Due date
- Product/Service
- Item description
- Item quantity
- Item rate
- Item amount
- Item tax code

## Kolonat për Bills

- Bill no.
- Supplier
- Bill Date
- Due Date
- Account
- Line Description
- Line Amount
- Line Tax Code

## Tax codes

Programi i nxjerr kodet si:

- VAT20
- VAT
- NO VAT
- EXEMPT

Në QuickBooks, këto mapohen me tax codes ekzistuese gjatë importit.

## Railway

Punon në Railway me të njëjtin konfigurim si V6.3.4:

- Volume: `/data`
- Google Sign-In: `GOOGLE_CLIENT_ID`
- Vetëm Rubin krijon user-a.

