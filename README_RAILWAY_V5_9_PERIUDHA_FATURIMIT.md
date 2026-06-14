# V5.9 - Periudha e faturimit

Ky version shton leximin dhe eksportin e periudhës së faturimit/shërbimit kur ajo ekziston në XML.

Kolonat e reja në Excel:

- `Periudha_Faturimit`
- `Periudha_Faturimit_Nga`
- `Periudha_Faturimit_Deri`
- `Ka_Periudhe_Faturimi`

Programi tenton të lexojë nyje si:

- `Period`
- `InvoicePeriod`
- `BillingPeriod`
- `SupplyPeriod`
- `ServicePeriod`
- `SupplyDateOrPeriod`
- `SupplyDate`

Nëse fatura nuk e ka periudhën në XML, kolonat dalin bosh dhe `Ka_Periudhe_Faturimi = Jo`.

Login mbetet:

- username: `rubin`
- password: `uejsi2025`

Nuk kërkon variables të reja në Railway.
