# V5.7 - Monedha më e qartë

Ky version rregullon nxjerrjen e monedhës/kursit kur XML-ja e Tatimeve e kthen si nyje direkte:

```xml
<Currency Code="EUR" ExRate="98.15" />
```

Ndryshimet:
- Parser-i lexon tani `Currency@Code` dhe `Currency@ExRate` direkt nga fatura.
- Çdo rresht artikulli trashëgon monedhën/kursin nga fatura.
- Shtohen kolonat: `Monedha_Qarte`, `Monedha`, `Kursi`, `Ka_Valute`, `Shenim_Monedha`.
- Excel komplet ka sheet të ri `Kontroll_Monedha`.
- Login mbetet fiks: `rubin` / `uejsi2025`.
- Nuk kërkohen variables të reja.
