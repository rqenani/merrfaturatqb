# V5.6 Monedha/Kursi Fix

Ky version lexon më mirë monedhën dhe kursin nga XML e Tatimeve.

Rastet e mbështetura përfshijnë fusha të sheshuara si:
- Fatura_Currency@Code
- Fatura_Currency@ExRate
- Currency@Code
- Currency@ExRate
- CurrencyCode / ExRate / ExchangeRate

Nëse XML nuk i përmban këto fusha, programi vendos ALL / 1.

Login mbetet fiks: rubin / uejsi2025. Nuk kërkohen variables të reja.
