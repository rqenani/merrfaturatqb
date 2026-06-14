# SelfCare Faturat Railway Super V5 - Rregullim blerjesh

Ky version rregullon eksportin e blerjeve/artikujve ne Excel.

Nuk kerkon ndryshim variables ne Railway. Leri sic jane.

Cfare ndryshon:
- Blerjet nuk renditen me sipas TVSH/TAX_FREE.
- Artikujt ruhen nen faturen perkatese, sipas rendit te fatures dhe rendit te artikullit.
- U shtua sheet `Blerje_Kontabel`, me kolona te pastra per kontabilitet.
- U shtua sheet `Kontroll_Fatura`, me total per fature.
- U shtua sheet `Totale_TVSH`, vetem si kontroll, pa prishur rendin e artikujve.
- Kolonat teknike `Artikull@...` pastrohen ne emra normal.
- Butoni kryesor i Excel-it hap workbook-un komplet.

Si ta perditesosh ne Railway:
1. Zëvendëso skedarët e projektit në GitHub me këtë version.
2. Mos ndrysho Variables.
3. Railway do bëjë redeploy automatik.
4. Pas hapjes, për blerjet përdor `Excel kryesor` ose `Blerje kontabël`.
