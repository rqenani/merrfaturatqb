# Railway Super V5.5 - Zero Variables

Ky version nuk kërkon Variables në Railway për login.

Login fiks:
- Username: rubin
- Password: uejsi2025

Në Railway mjafton:
1. Ngarko kodin në GitHub.
2. Railway bën deploy me Dockerfile.
3. Vendos Volume në path `/data` që të ruhen profilet/certifikatat/eksportet.
4. Hap domain-in dhe hyr me rubin / uejsi2025.

Mos shto APP_ADMIN_USERNAME, APP_ADMIN_PASSWORD, APP_ADMIN_TOKEN. Edhe nëse ekzistojnë, ky version i injoron për login.

APP_SECRET_KEY mund të mbetet nëse e ke vendosur më parë, sepse ndihmon të hapen certifikatat e ruajtura më parë. Nëse s’e ke, programi krijon vetë `/data/master.key`.

Blerjet: TVSH 20%, TVSH 0% dhe TAX_FREE dalin në të njëjtat kolona: Vlera_pa_TVSH, Norma_TVSH, TVSH, Vlera_me_TVSH, Kategoria_TVSH.
Monedha/Kursi dalin nëse i sjell XML; ndryshe vendos ALL/1.
