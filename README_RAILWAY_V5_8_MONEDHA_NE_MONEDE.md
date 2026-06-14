# V5.8 - Monedha/Kursi me vlera ne monedhe origjinale

Ky version lexon `<Currency Code="..." ExRate="..."/>` nga XML-ja e Tatimeve dhe sqaron qe:

- `TotPrice`, `TaxFreeAmt`, `PB/PA/VA` zakonisht vijne ne ALL nga Tatimet.
- per faturat ne valute shtohen kolona te vecanta `*_ALL` dhe `*_ne_Monedhe`.

Shembull: `TotPrice=191160`, `Currency Code=EUR`, `ExRate=95.58` del:

- `Totali_ALL = 191160`
- `Totali_ne_Monedhe = 2000`
- `Monedha_Qarte = EUR @ 95.58`

Login mbetet fiks:

- username: `rubin`
- password: `uejsi2025`

Nuk ka nevoje te ndryshosh variables ne Railway.
