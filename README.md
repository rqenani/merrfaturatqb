# SelfCare Faturat Manager V5.12

Version me UI të re profesionale, user profiles dhe company switch.

- Çdo user ka ndërmarrjet/proflet e veta.
- Çdo ndërmarrje ka 1 certifikatë dhe 1 profil.
- Switch për të ndërruar ndërmarrjen aktive.
- Ruhet e gjithë logjika e V5.11: monedhë, kurs, ALL/monedhë origjinale, SupplyDateOrPeriod, blerje/shitje, korrektuese.

Login default: `rubin` / `uejsi2025`.

---

# SelfCare Faturat Manager V1.6



Ky version shton butona shkarkimi pas cdo kerkese:

- Shkarko XML kerkesen e nenshkruar
- Shkarko pergjigjen XML nga Tatimet
- Shkarko Excel XLSX
- Shkarko CSV

Nese opsioni “vetem gjenero XML” eshte i aktivizuar, programi nuk merr faturat reale. Ai krijon vetem XML-n e nenshkruar per kontroll.

Per faturat reale:

1. Zgjidh profilin.
2. Vendos datat.
3. Zgjidh Shitje/Blerje/Te gjitha.
4. Hiq shenjen te “vetem gjenero XML”.
5. Kliko “Shkarko faturat”.
6. Perdor butonat qe shfaqen te seksioni Rezultati.

Start ne Windows:

```bat
START_WINDOWS.bat
```

Pastaj hap:

```text
http://127.0.0.1:8000
```

Mos dergo certifikaten dhe password-in ne chat ose ne faqe publike.

---

# Qenani SelfCare / Fiskalizimi Invoice Manager - V1

Program lokal per menaxhimin e profileve te subjekteve, ngarkimin e certifikates PFX/P12 dhe kerkimin e faturave nga sherbimi zyrtar SOAP i fiskalizimit.

## Çfare ben V1

- Krijon profil per çdo subjekt/klient: emer, NIPT, ambient test/prod, WSDL/endpoint.
- Ngarkon certifikate `.p12` ose `.pfx` dhe e ruan te enkriptuar ne kompjuterin lokal.
- Password-i mund te mos ruhet; mund ta vendosesh vetem ne momentin e shkarkimit.
- Teston nese certifikata hapet me password-in e dhene.
- Gjeneron SOAP/XML per `GetInvoicesRequest`, e nenshkruan me certifikaten dhe e dergon te endpoint-i i zgjedhur.
- Ruaj përgjigjen XML dhe ben eksport CSV/XLSX me parser gjenerik.

## E rendesishme

Mos e ngarko certifikaten dhe password-in ne faqe publike, Netlify, Firebase frontend ose ne ChatGPT. Ky projekt eshte menduar te punoje ne kompjuter lokal ose ne server privat te kontrolluar nga ty.

Ky version ka motorin teknik per SOAP/XML signature, por lidhja finale varet nga skema ekzakte e DPT per `GetInvoicesRequest`. Endpoint-et dhe fushat mund te ndryshojne, prandaj testimi duhet bere fillimisht ne ambientin TEST me nje certifikate test.

## Instalimi ne Windows

1. Shkarko dhe shpaketo ZIP-in.
2. Hap folderin.
3. Kliko dy here `START_WINDOWS.bat`.
4. Kur te hapet serveri, shko ne browser:

```
http://127.0.0.1:8000
```

## Endpoint-e referuese

WSDL test:

```
https://efiskalizimi-test.tatime.gov.al/FiscalizationDataService-v1/FiscalizationDataService.wsdl
```

WSDL prod:

```
https://efiskalizimi.tatime.gov.al/FiscalizationDataService-v1/FiscalizationDataService.wsdl
```

## Rrjedha e punes

1. Shto profilin e subjektit.
2. Ngarko certifikaten `.p12/.pfx`.
3. Vendos password-in dhe kliko `Test certifikaten`.
4. Zgjidh periudhen dhe llojin e faturave.
5. Kliko `Shkarko faturat`.
6. Kontrollo folderin `exports/` per XML/CSV/XLSX.

## Shënim per zhvillim

Skedari kryesor per SOAP eshte:

```
app/fiscalization_client.py
```

Nëse DPT kërkon fushë tjetër specifike brenda `GetInvoicesRequest`, ndrysho funksionin:

```
build_get_invoices_xml(...)
```


## Ndryshime V1.2
- U shtua atributi `Version="3"` te `GetInvoicesRequest`, sepse XSD i Fiscalization Data Service e kërkon detyrimisht.
- Ky patch rregullon gabimin: `Attribute 'Version' must appear on element 'GetInvoicesRequest'`.


## Ndryshime V1.4

- Rregulluar struktura e XML sipas XSD: elementi duhet të jetë `InvoicesRequestBody`, jo `InvoicesRequest`.
- Atributet janë `FromDate`, `ToDate`, `InvTransactionType`, `Page`.
- `Version="3"` mbetet te `GetInvoicesRequest`.
- Datat nga UI kthehen automatikisht në format ISO me orë dhe zonë `Europe/Tirane`.
- Opsioni “Shitje + Blerje” bën dy kërkesa SOAP: `SALES` dhe `PURCHASES`.


## Ndryshim V1.4

- U rregullua gabimi `Code=29 Validation failed with signature value wrong`.
- XML-i i nënshkruar nuk serializohet më me `pretty_print=True`, sepse hapësirat/newline pas nënshkrimit prishin `DigestValue`.
- U shtua verifikim lokal i firmës përpara dërgimit te Tatimet.

## Ndryshim V1.5

- U rregullua gabimi lokal i verifikimit të firmës digjitale: `replace() should be called on dataclass instances`.
- `expect_config=None` u hoq nga `XMLVerifier().verify()` sepse `signxml 4.x` nuk e pranon `None` në atë parametër.
- XML-i i firmosur vazhdon të ruhet pa `pretty_print`, që të mos prishet `DigestValue`.


## Ndryshim V1.6

Patch per gabimin `Code=29 Signature value wrong`:

- Signature tani del me namespace default si ne shembujt zyrtare: `<Signature xmlns="http://www.w3.org/2000/09/xmldsig#">`.
- U hoq `xmlns:ns2` i panevojshem nga root-i i request-it.
- Programi verifikon lokalisht jo vetem nyjen e firmosur, por edhe SOAP-in final te serializuar qe dergohet te Tatimet.
- Nese firma prishet nga serializimi/namespace, programi ndalon para dergimit dhe jep gabim lokal.

Nese edhe ky version merr `Code=29` nga serveri, por verifikimi lokal kalon, atehere problemi ka shume gjasa te jete te certifikata/ambienti ose tek kerkesat specifike te validatorit te DPT-se.


## V1.7
- Rregulluar eksporti kur `Invoices count=0`: nuk krijohet më rresht bosh si faturë.
- Shtuar eksporti `Excel komplet` me dy fletë: `Faturat` dhe `Artikujt`.
- Pas marrjes së faturave sipas periudhës, programi bën automatikisht kërkesë shtesë sipas FIC për çdo faturë, që të marrë rreshtat e artikujve kur shërbimi i kthen.
- Shtuar butona të veçantë për `Excel artikuj`, `CSV artikuj`, `Excel përmbledhje`, `CSV përmbledhje`.


## V5.10
Shton kolonat e qarta për periudhën e shërbimit/faturimit brenda faturës: `Periudha_Sherbimit`, `Sherbimi_Nga`, `Sherbimi_Deri`, `Muaji_Sherbimit`, `Ndryshon_Nga_Data_Fatures`.

## V5.11 - Periudha e Shërbimit

Lexon nyjën `SupplyDateOrPeriod Start/End` nga XML dhe e shfaq qartë në Excel si periudhë shërbimi/faturimi.

---

## V6.0 Accounting Hub
Shiko `README_RAILWAY_V6_ACCOUNTING_HUB.md` për versionin e ri me UI elitare, Invoices/Bills, ruajtje të faturave në databazë dhe import masiv XML-first.

## V6.1 Timeout Safe

Për subjekte me volum të madh, përdor gjithmonë Import Center > XML-first masiv. Importet nuk punojnë më si request i gjatë sinkron; nisen si background job që të shmanget gabimi “Përgjigje jo JSON” dhe timeout në Railway/browser.

---

## V6.3 — Google Sign-In

Shtohet hyrja me Google dhe izolimi i te dhenave per cdo user. Vendos `GOOGLE_CLIENT_ID` ne Railway Variables dhe redeploy. Cdo user ka ndermarrjet/certifikatat e veta.
