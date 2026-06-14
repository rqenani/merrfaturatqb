const $ = (id) => document.getElementById(id);
const TOKEN_KEY = 'qenani_fiscalhub_token_v6';
let token = localStorage.getItem(TOKEN_KEY) || '';
let profiles = [];
let selectedProfileId = localStorage.getItem('qenani_selected_profile_v6') || '';
let defaults = {};
let invoiceDirection = 'SALES';
let googleSignInReady = false;
let googleSignInLoading = false;
let currentUserData = null;

const els = {
  loginScreen: $('loginScreen'), appShell: $('appShell'), companySwitch: $('companySwitch'), output: $('output'), links: $('resultLinks'), summary: $('resultSummary')
};

function esc(v){return String(v ?? '').replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));}
function fmt(n){ if(n===null||n===undefined||n==='') return '0'; const x=Number(n); return Number.isFinite(x)?x.toLocaleString('sq-AL',{maximumFractionDigits:2}):String(n); }
function money(n){ return `${fmt(n)} ALL`; }
function getHeaders(){ return token ? {Authorization:`Bearer ${token}`} : {}; }
async function readResponse(res){ const text=await res.text(); try{return text?JSON.parse(text):{};}catch(e){ const isHtml=/<!doctype|<html|Application failed|upstream|timeout/i.test(text); return {detail:isHtml?'Serveri ktheu HTML/timeout, jo JSON. Përdor importin background XML-first dhe kontrollo historikun.':'Përgjigje jo JSON', status:res.status, preview:text.slice(0,1200)} } }
async function api(url,opt={}){ const headers={...(opt.headers||{}),...getHeaders()}; const res=await fetch(url,{...opt,headers}); const data=await readResponse(res); if(res.status===401){logoutLocal(); showLogin(data.detail||'Duhet login.'); throw data;} if(!res.ok) throw data; return data; }
async function postForm(url, form){ return api(url,{method:'POST', body:form}); }
function toast(msg,type='ok'){ const d=document.createElement('div'); d.className=`toast ${type}`; d.textContent=msg; document.body.appendChild(d); setTimeout(()=>d.remove(),3300); }
function show(obj){ els.output.textContent = typeof obj === 'string' ? obj : JSON.stringify(obj,null,2); renderDownloads(obj); }
function selectedProfile(){ return profiles.find(p=>String(p.id)===String(selectedProfileId)) || null; }
function logoutLocal(){ token=''; localStorage.removeItem(TOKEN_KEY); }
function setToken(t){ token=t||''; if(token)localStorage.setItem(TOKEN_KEY,token); else localStorage.removeItem(TOKEN_KEY); }

function showLogin(msg=''){
  els.loginScreen.classList.remove('hidden'); els.appShell.classList.add('hidden');
  $('loginError').textContent = msg || '';
  initGoogleSignIn().catch(()=>{});
}
function showApp(user){
  els.loginScreen.classList.add('hidden'); els.appShell.classList.remove('hidden');
  if(user){ currentUserData=user; $('currentUser').textContent = user.display_name || user.email || user.username || 'user'; document.body.dataset.role = user.role || 'user'; document.querySelectorAll('[data-owner-only]').forEach(el=>{ el.style.display = (user.role==='owner'||user.role==='admin') ? '' : 'none'; }); }
}

function loadGoogleScript(){
  return new Promise((resolve,reject)=>{
    if(window.google?.accounts?.id) return resolve();
    const existing=document.querySelector('script[data-google-gsi="1"]');
    if(existing){ existing.addEventListener('load',resolve,{once:true}); existing.addEventListener('error',reject,{once:true}); return; }
    const s=document.createElement('script');
    s.src='https://accounts.google.com/gsi/client';
    s.async=true; s.defer=true; s.dataset.googleGsi='1';
    s.onload=resolve; s.onerror=reject;
    document.head.appendChild(s);
  });
}
async function initGoogleSignIn(){
  if(googleSignInReady || googleSignInLoading) return;
  googleSignInLoading = true;
  const hint=$('googleHint'), box=$('googleSignInBox'), button=$('googleButton');
  try{
    const res=await fetch('/api/auth/google-config');
    const cfg=await readResponse(res);
    if(!cfg.enabled){ box?.classList.add('disabled'); if(hint) hint.textContent='Google Sign-In nuk është aktivizuar ende. Vendos GOOGLE_CLIENT_ID në Railway.'; return; }
    await loadGoogleScript();
    if(!window.google?.accounts?.id) throw new Error('Google Identity Services nuk u ngarkua.');
    window.google.accounts.id.initialize({
      client_id: cfg.client_id,
      callback: handleGoogleCredential,
      auto_select: false,
      cancel_on_tap_outside: true
    });
    if(button){ button.innerHTML=''; window.google.accounts.id.renderButton(button,{theme:'outline',size:'large',text:'signin_with',shape:'pill',width:300}); }
    if(hint) hint.textContent = cfg.controlled_users ? 'Hyrja me Google lejohet vetëm pasi Rubin ta ketë krijuar user-in.' : (cfg.restricted ? 'Hyr me email-in e lejuar nga administratori.' : 'Çdo user që hyn me Google ka ndërmarrjet dhe certifikatat e veta.');
    box?.classList.remove('disabled');
    googleSignInReady = true;
  }catch(e){ if(hint) hint.textContent='Google Sign-In nuk u ngarkua. Mund të hysh me username/password.'; }
  finally{ googleSignInLoading=false; }
}
async function handleGoogleCredential(response){
  try{
    const f=new FormData();
    f.append('credential', response.credential || '');
    const res=await fetch('/api/auth/google',{method:'POST',body:f});
    const data=await readResponse(res);
    if(!res.ok) throw data;
    setToken(data.token);
    showApp(data.user);
    await bootAuthed();
    toast('Hyrje me Google u krye.');
  }catch(err){ $('loginError').textContent = err.detail || JSON.stringify(err,null,2); }
}
window.handleGoogleCredential = handleGoogleCredential;

function setView(viewId, navBtn){
  document.querySelectorAll('.view').forEach(v=>v.classList.remove('active-view'));
  document.querySelectorAll('.nav').forEach(n=>n.classList.remove('active'));
  $(viewId)?.classList.add('active-view');
  if(navBtn) navBtn.classList.add('active');
  const titles = {
    dashboardView:['Pult','Pamje e shpejtë mbi ndërmarrjen aktive, faturat dhe importet.'],
    invoicesView:[invoiceDirection==='SALES'?'Shitje / Invoices':'Blerje / Bills','Faturat e ruajtura nga importet XML/SelfCare.'],
    importsView:['Import Center','SelfCare XML-first, XML/ZIP dhe parsing në moment të dytë.'],
    reportsView:['Raportet','Excel kontabël, XML ZIP dhe historik importesh.'],
    companiesView:['Ndërmarrjet','Multi-ndërmarrje me një certifikatë për çdo profil.'],
    certificateView:['Certifikata','Administrim i certifikatës për ndërmarrjen aktive.'],
    usersView:['User-at','Rubin kontrollon kush hyn dhe sa ndërmarrje mund të mbajë secili.']
  }[viewId] || ['Fiscal Hub',''];
  $('pageTitle').textContent = titles[0]; $('pageSubtitle').textContent = titles[1];
  if(viewId==='invoicesView') loadInvoices().catch(e=>show(e));
  if(viewId==='reportsView') loadImports().catch(e=>show(e));
  if(viewId==='dashboardView') loadDashboard().catch(e=>show(e));
}

document.querySelectorAll('.nav').forEach(btn=>btn.addEventListener('click',()=>{
  invoiceDirection = btn.dataset.direction || invoiceDirection;
  if(btn.dataset.direction){ $('invoiceTitle').textContent = invoiceDirection==='SALES'?'Shitje / Invoices':'Blerje / Bills'; $('invoiceKicker').textContent = invoiceDirection==='SALES'?'Invoices':'Bills'; }
  setView(btn.dataset.view, btn);
}));
document.querySelectorAll('[data-goto]').forEach(btn=>btn.addEventListener('click',()=>setView(btn.dataset.goto, document.querySelector(`.nav[data-view="${btn.dataset.goto}"]`))));

async function loadDefaults(){ defaults = await api('/api/defaults'); applyEnvDefaults(); }
function applyEnvDefaults(){ const env=$('environment')?.value || 'prod'; const d=defaults[env]||{}; if($('wsdl_url')) $('wsdl_url').value=d.wsdl_url||''; if($('service_url')) $('service_url').value=d.service_url||''; }
$('environment')?.addEventListener('change', applyEnvDefaults);

function renderProfiles(){
  if(!profiles.length){ els.companySwitch.innerHTML='<option value="">Nuk ka ndërmarrje</option>'; selectedProfileId=''; localStorage.removeItem('qenani_selected_profile_v6'); }
  else{
    if(!profiles.some(p=>String(p.id)===String(selectedProfileId))) selectedProfileId=String(profiles[0].id);
    els.companySwitch.innerHTML = profiles.map(p=>`<option value="${p.id}">${esc(p.company_name)} · ${esc(p.nipt)}</option>`).join('');
    els.companySwitch.value = selectedProfileId;
    localStorage.setItem('qenani_selected_profile_v6', selectedProfileId);
  }
  renderCompanyInfo();
  renderCompanyCards();
}
function renderCompanyInfo(){
  const p=selectedProfile();
  $('heroCompany').textContent = p ? p.company_name : 'Shto ose zgjidh një ndërmarrje';
  $('heroMeta').textContent = p ? `${p.nipt} · ${String(p.environment||'').toUpperCase()} · ${p.has_saved_password?'certifikatë me password të ruajtur':'certifikatë kërkon password'}` : '1 ndërmarrje = 1 profil + 1 certifikatë + faturat e veta.';
  $('certStatus').textContent = p ? (p.has_saved_password?'Certifikata është aktive me password të ruajtur':'Certifikata është aktive, por kërkon password') : 'Asnjë ndërmarrje aktive';
  $('activeCertName').textContent = p ? (p.certificate_filename || 'Certifikatë e ruajtur') : 'Zgjidh ndërmarrje nga switch-i.';
}
function renderCompanyCards(){
  const box=$('companiesList');
  if(!box) return;
  if(!profiles.length){ box.innerHTML='<span class="muted">Nuk ka profile.</span>'; return; }
  box.innerHTML = profiles.map(p=>`<div class="company-card ${String(p.id)===String(selectedProfileId)?'active':''}"><div><b>${esc(p.company_name)}</b><small>${esc(p.nipt)} · ${esc(String(p.environment||'').toUpperCase())}</small></div><button class="btn light" data-select-company="${p.id}">Zgjidh</button></div>`).join('');
  box.querySelectorAll('[data-select-company]').forEach(b=>b.addEventListener('click',()=>{ selectedProfileId=String(b.dataset.selectCompany); localStorage.setItem('qenani_selected_profile_v6',selectedProfileId); renderProfiles(); loadDashboard().catch(show); }));
}
async function loadProfiles(){ profiles = await api('/api/profiles'); renderProfiles(); }

async function loadDashboard(){
  const p=selectedProfile();
  const data = await api(`/api/dashboard${p?`?profile_id=${p.id}`:''}`);
  $('mProfiles').textContent = fmt(data.profiles);
  $('mSalesCount').textContent = fmt(data.sales_count);
  $('mSalesTotal').textContent = money(data.sales_total);
  $('mPurchaseCount').textContent = fmt(data.purchase_count);
  $('mPurchaseTotal').textContent = money(data.purchase_total);
  $('mCurrency').textContent = fmt(data.currency_count);
  $('mService').textContent = fmt(data.service_count);
  $('mCorrective').textContent = fmt(data.corrective_count);
  const imports=data.last_imports||[];
  $('lastImports').innerHTML = imports.length ? imports.map(importItem).join('') : '<span class="muted">Ende pa importe.</span>';
}
function importItem(r){ return `<div class="list-item"><div><b>${esc(r.direction)} · ${esc(r.source)}</b><small>${esc(r.company_name||'')} · ${esc(r.date_from||'')} - ${esc(r.date_to||'')} · ${esc(r.message||'')}</small></div><span class="badge ${r.status==='error'?'red':'blue'}">${esc(r.status)} · ${fmt(r.rows_count)}</span></div>`; }
async function loadImports(){
  const p=selectedProfile();
  const data=await api(`/api/imports${p?`?profile_id=${p.id}`:''}`);
  $('importsList').innerHTML=(data.rows||[]).length ? data.rows.map(importItem).join('') : '<span class="muted">Ende pa historik importi.</span>';
}

function invoiceTableHeaders(){
  return ['Data','Nr','Palë','NIPT','Totali ALL','Monedha','Periudha','FIC','Status'];
}
function invoiceRow(r){
  const status = r.is_corrective ? '<span class="badge red">Korrigjuese</span>' : (r.has_service_period?'<span class="badge amber">Periudhë</span>':'<span class="badge">OK</span>');
  const cur = r.has_currency ? `<span class="badge blue">${esc(r.currency)} @ ${fmt(r.exchange_rate)}</span>` : '<span class="muted">ALL</span>';
  const period = r.has_service_period ? `${esc(r.service_start)} → ${esc(r.service_end)}` : '<span class="muted">—</span>';
  return `<tr data-invoice-id="${r.id}"><td>${esc(r.invoice_date||'')}</td><td><b>${esc(r.invoice_no||'')}</b></td><td>${esc(r.party_name||'')}</td><td>${esc(r.party_nipt||'')}</td><td class="amount">${fmt(r.total_all)}</td><td>${cur}</td><td>${period}</td><td>${esc(r.fic||'')}</td><td>${status}</td></tr>`;
}
function firstVal(obj, keys){
  for(const k of keys){ if(obj && obj[k] !== undefined && obj[k] !== null && obj[k] !== '') return obj[k]; }
  return '';
}
function numVal(v){
  if(v===undefined || v===null || v==='') return null;
  const n = Number(String(v).replace(/\s/g,'').replace(',','.'));
  return Number.isFinite(n) ? n : null;
}
function firstNum(obj, keys){
  for(const k of keys){ const n=numVal(obj?.[k]); if(n!==null) return n; }
  return null;
}
function lineAmounts(it){
  const qty = firstNum(it,['Sasia','Artikull_Q','Artikull_Qty','Quantity']) ?? 1;
  let unitPrice = firstNum(it,['Cmimi_pa_TVSH_ALL','Cmimi_pa_TVSH','Artikull_UPB','UnitPriceBeforeVAT']);
  let net = firstNum(it,['Vlera_pa_TVSH_ALL','Vlera_pa_TVSH','Artikull_PB','Artikull_PriceBefVAT','Artikull_PriceBeforeVAT','Artikull_Amount','Artikull_TaxFreeAmt','Artikull_ExemptFromVAT']);
  let gross = firstNum(it,['Vlera_me_TVSH_ALL','Vlera_me_TVSH','Artikull_PA','Artikull_TotPrice','Artikull_GrossAmount','GrossAmount']);
  let vat = firstNum(it,['Artikull_VA','Artikull_VATAmt','Artikull_TaxAmt','Artikull_VATAmount','TaxAmt']);
  const vatRate = firstNum(it,['Norma_TVSH','Artikull_VR','Artikull_VATRate','VATRate']);
  if(net===null && gross!==null && vat!==null) net = gross - vat;
  if(gross===null && net!==null && vat!==null) gross = net + vat;
  if(vat===null && net!==null && gross!==null) vat = gross - net;
  if((net===null || Math.abs(net)<0.000001) && (gross===null || Math.abs(gross)<0.000001)){
    vat = 0; if(net===null) net=0; if(gross===null) gross=0;
  }
  if(unitPrice===null && net!==null && qty) unitPrice = net / qty;
  return {qty, unitPrice: unitPrice ?? 0, net: net ?? 0, vat: vat ?? 0, gross: gross ?? ((net??0)+(vat??0)), vatRate};
}
function invoiceItemsForRender(r, invoiceDesc){
  const raw = r.raw || {};
  const items = Array.isArray(raw.Artikuj_Render) ? raw.Artikuj_Render : [];
  if(items.length){
    return items.map((it,idx)=>{
      const a=lineAmounts(it);
      return {
        nr: firstVal(it,['Nr','Artikull_Rreshti','Rreshti']) || (idx+1),
        desc: firstVal(it,['Artikulli','Pershkrimi','Item_Description','Item_Name','Artikull_N','N']) || '—',
        code: firstVal(it,['Kodi_Artikullit','Artikull_C','Artikull_Code','Code']),
        unit: firstVal(it,['Njesia','Artikull_U','Artikull_Unit','Unit']),
        qty: a.qty,
        unitPrice: a.unitPrice,
        net: a.net,
        vatRate: a.vatRate ?? firstVal(it,['Norma_TVSH','Artikull_VR','VATRate']),
        vat: a.vat,
        gross: a.gross
      };
    });
  }
  const total = numVal(r.total_all) ?? numVal(raw.Fatura_TotPrice) ?? 0;
  const vat = numVal(r.vat_amount) ?? numVal(r.vat_all) ?? numVal(raw.Fatura_TotVATAmt) ?? 0;
  const net = numVal(r.net_amount) ?? numVal(r.tax_free_all) ?? numVal(raw.Fatura_TotPriceWoVAT) ?? (total-vat);
  return [{nr:1, desc:invoiceDesc, code:'', unit:'', qty:1, unitPrice:net, net, vatRate:'', vat, gross:total}];
}
function invoiceTotals(r, invoiceDesc){
  const raw=r.raw||{};
  let total = numVal(r.total_all) ?? numVal(raw.Fatura_TotPrice) ?? 0;
  let vat = numVal(r.vat_amount) ?? numVal(r.vat_all) ?? numVal(raw.Fatura_TotVATAmt) ?? 0;
  let net = numVal(r.net_amount) ?? numVal(r.tax_free_all) ?? numVal(raw.Fatura_TotPriceWoVAT) ?? null;
  const items=invoiceItemsForRender(r, invoiceDesc);
  if(items.length){
    const sn=items.reduce((a,x)=>a+(numVal(x.net)||0),0);
    const sv=items.reduce((a,x)=>a+(numVal(x.vat)||0),0);
    const sg=items.reduce((a,x)=>a+(numVal(x.gross)||0),0);
    if(Math.abs(sn)>0.000001) net=sn;
    if(Math.abs(sv)>0.000001) vat=sv;
    if((!total || Math.abs(total)<0.000001) && Math.abs(sg)>0.000001) total=sg;
  }
  if(net===null) net=total-vat;
  return {net, vat, total};
}
function renderInvoiceLines(r, invoiceDesc){
  return invoiceItemsForRender(r, invoiceDesc).map(it=>{
    const code = it.code ? `<small>Kodi: ${esc(it.code)}</small>` : '';
    const rate = it.vatRate ? `<small>Norma: ${esc(it.vatRate)}%</small>` : '';
    return `<tr>
      <td>${esc(it.nr)}</td>
      <td><b>${esc(it.desc)}</b>${code}</td>
      <td class="amount">${esc(it.unit || '—')}</td>
      <td class="amount">${fmt(it.qty)}</td>
      <td class="amount">${fmt(it.unitPrice)}</td>
      <td class="amount">${fmt(it.net)}</td>
      <td class="amount">${fmt(it.vat)}${rate}</td>
      <td class="amount">${fmt(it.gross)}</td>
    </tr>`;
  }).join('');
}
async function loadInvoices(){
  const p=selectedProfile();
  const q=encodeURIComponent($('invoiceSearch').value||'');
  const url = `/api/invoices?direction=${invoiceDirection}&limit=300${p?`&profile_id=${p.id}`:''}${q?`&q=${q}`:''}`;
  const data=await api(url);
  $('invoiceTitle').textContent = invoiceDirection==='SALES'?'Shitje / Invoices':'Blerje / Bills';
  $('invoiceKicker').textContent = invoiceDirection==='SALES'?'Invoices':'Bills';
  const table=$('invoiceTable');
  table.querySelector('thead').innerHTML = `<tr>${invoiceTableHeaders().map(h=>`<th>${h}</th>`).join('')}</tr>`;
  table.querySelector('tbody').innerHTML = (data.rows||[]).length ? data.rows.map(invoiceRow).join('') : `<tr><td colspan="9" class="muted">Nuk ka ende fatura të ruajtura. Bëj import nga SelfCare/XML.</td></tr>`;
  table.querySelectorAll('[data-invoice-id]').forEach(tr=>tr.addEventListener('click',()=>openInvoice(tr.dataset.invoiceId)));
}
async function openInvoice(id){
  const data=await api(`/api/invoices/${id}`); const r=data.invoice;
  const isSales = r.direction === 'SALES';
  const printUrl = `/api/invoices/${id}/print?token=${encodeURIComponent(token)}`;
  let net = 0, vat = 0, total = 0;
  const currencyBlock = r.has_currency ? `<div class="doc-pill blue"><span>Monedha</span><b>${esc(r.currency)} @ ${fmt(r.exchange_rate)}</b><small>${fmt(r.total_currency)} ${esc(r.currency)}</small></div>` : `<div class="doc-pill"><span>Monedha</span><b>ALL</b><small>Pa valutë</small></div>`;
  const serviceBlock = r.has_service_period ? `<div class="doc-pill amber"><span>Periudha</span><b>${esc(r.service_start)} → ${esc(r.service_end)}</b><small>Muaji: ${esc(r.service_month||'')}</small></div>` : `<div class="doc-pill"><span>Periudha</span><b>—</b><small>Nuk ka SupplyDateOrPeriod</small></div>`;
  const corrective = r.is_corrective ? `<span class="invoice-watermark">KORRIGJUESE</span>` : '';
  const raw = r.raw || {};
  const invoiceDesc = raw.Pershkrimi_Fatures || raw.Artikujt_Pershkrim || raw.Artikulli || raw.Pershkrimi ||
    (r.has_service_period ? `Shërbim / furnizim për periudhën ${r.service_start||''} – ${r.service_end||''}` :
      (isSales ? `Faturë shitje${r.buyer_name ? ' për ' + r.buyer_name : ''}` : `Faturë blerje${r.seller_name ? ' nga ' + r.seller_name : ''}`));
  ({net, vat, total} = invoiceTotals(r, invoiceDesc));
  $('drawerBody').innerHTML = `
    <div class="invoice-document">
      ${corrective}
      <div class="invoice-toolbar">
        <div><p class="kicker">${isSales?'Invoice · Shitje':'Bill · Blerje'}</p><h2>${esc(isSales?'Faturë shitje':'Faturë blerje')}</h2></div>
        <div class="btn-row"><a class="btn primary" href="${printUrl}" target="_blank">Hap / Printo / PDF</a></div>
      </div>
      <div class="invoice-top">
        <div><span>Shitësi</span><b>${esc(r.seller_name||'')}</b><small>${esc(r.seller_nipt||'')}</small></div>
        <div><span>Blerësi</span><b>${esc(r.buyer_name||'')}</b><small>${esc(r.buyer_nipt||'')}</small></div>
      </div>
      <div class="doc-number">
        <div><span>Nr. fature</span><b>${esc(r.invoice_no||'—')}</b></div>
        <div><span>Datë</span><b>${esc(r.invoice_date||'—')}</b></div>
        <div><span>FIC</span><b>${esc(r.fic||'—')}</b></div>
      </div>
      <div class="doc-pills">${currencyBlock}${serviceBlock}<div class="doc-pill"><span>Lloji</span><b>${esc(r.type_of_invoice||'—')}</b><small>${r.is_corrective?'Korrigjuese':'Nga XML/SelfCare'}</small></div></div>
      <table class="doc-lines"><thead><tr><th>#</th><th>Përshkrimi</th><th class="amount">Njësia</th><th class="amount">Sasia</th><th class="amount">Çmimi pa TVSH</th><th class="amount">Vlera pa TVSH</th><th class="amount">TVSH</th><th class="amount">Vlera me TVSH</th></tr></thead><tbody>${renderInvoiceLines(r, invoiceDesc)}</tbody></table>
      <div class="doc-totalbox"><div><span>Vlera pa TVSH</span><b>${fmt(net)} ALL</b></div><div><span>TVSH</span><b>${fmt(vat)} ALL</b></div>${r.has_currency?`<div><span>Totali në monedhë</span><b>${fmt(r.total_currency)} ${esc(r.currency)}</b></div>`:''}<div class="grand"><span>Totali</span><b>${fmt(total)} ALL</b></div></div>
      <details><summary>Të dhënat XML / raw</summary><pre class="raw-json">${esc(JSON.stringify(r.raw||{},null,2))}</pre></details>
      <p class="muted">Ky është vetëm rindërtim vizual nga faturat e importuara. Nuk krijon faturë të re, nuk nënshkruan dhe nuk dërgon në Tatime.</p>
    </div>`;
  $('drawer').classList.remove('hidden');
}
$('closeDrawer').onclick=()=>$('drawer').classList.add('hidden');
$('drawer').addEventListener('click',e=>{ if(e.target.id==='drawer') $('drawer').classList.add('hidden'); });

function flattenResults(obj){
  const out=[];
  function walk(o){ if(!o||typeof o!=='object') return; if(o.exports) out.push(o); if(Array.isArray(o.results)) o.results.forEach(walk); if(o.result) walk(o.result); }
  walk(obj); return out;
}
function renderDownloads(data){
  const items=flattenResults(data); const links=[]; let rows=0, itemsCount=0;
  items.forEach(x=>{ rows += Number(x.rows||x.invoice_count||0); itemsCount += Number(x.item_rows||0); const ex=x.exports||{}; Object.entries(ex).forEach(([k,v])=>{ if(v) links.push(`<a class="download" href="/api/export?path=${encodeURIComponent(v)}&token=${encodeURIComponent(token)}" target="_blank">${esc(k)}</a>`); }); if(x.raw_xml_zip) links.push(`<a class="download" href="/api/export?path=${encodeURIComponent(x.raw_xml_zip)}&token=${encodeURIComponent(token)}" target="_blank">raw_xml_zip</a>`); if(x.detail_xml_zip) links.push(`<a class="download" href="/api/export?path=${encodeURIComponent(x.detail_xml_zip)}&token=${encodeURIComponent(token)}" target="_blank">detail_xml_zip</a>`); });
  els.links.innerHTML = links.length ? links.join('') : '<span class="muted">Nuk ka file për shkarkim.</span>';
  els.summary.innerHTML = items.length ? `<div class="chip"><span>Fatura</span><b>${fmt(rows)}</b></div><div class="chip"><span>Artikuj</span><b>${fmt(itemsCount)}</b></div><div class="chip"><span>File</span><b>${links.length}</b></div>` : '';
}
async function pollJob(jobId){
  for(let i=0;i<720;i++){
    await new Promise(r=>setTimeout(r,i<10?1500:3000));
    const job=await api(`/api/jobs/${jobId}`);
    show(job);
    if(job.status==='done') return job.result;
    if(job.status==='error') throw job;
  }
  throw {detail:'Job po zgjat shumë. Kontrollo historikun/importet më vonë.'};
}
async function downloadSelected(forceDetails=false){
  const p=selectedProfile(); if(!p){toast('Zgjidh ose shto një ndërmarrje.','err'); return;}
  const f=new FormData();
  f.append('password',$('certPassword').value||''); f.append('date_from',$('dateFrom').value); f.append('date_to',$('dateTo').value); f.append('direction',$('direction').value);
  f.append('dry_run',$('dryRun').checked?'true':'false'); f.append('fetch_details',(forceDetails||$('modeDetails').checked)?'true':'false'); f.append('max_details',$('maxDetails').value||'0'); f.append('max_pages',$('maxPages').value||'500');
  try{ toast('Importi nisi në background.'); const job=await postForm(`/api/profiles/${p.id}/download-invoices-job`,f); show(job); const res=await pollJob(job.job_id); show(res); await loadDashboard(); await loadImports(); }
  catch(e){ show(e); toast(e.detail||'Gabim gjatë importit.','err'); }
}

function setDefaultDates(){ const t=new Date(); const first=new Date(t.getFullYear(),t.getMonth(),1); const a=first.toISOString().slice(0,10), b=t.toISOString().slice(0,10); if($('dateFrom')) $('dateFrom').value=a; if($('dateTo')) $('dateTo').value=b; if($('qbDateFrom')) $('qbDateFrom').value=a; if($('qbDateTo')) $('qbDateTo').value=b; }

$('loginForm').addEventListener('submit',async e=>{ e.preventDefault(); try{ const res=await fetch('/api/auth/login',{method:'POST',body:new FormData(e.currentTarget)}); const data=await readResponse(res); if(!res.ok) throw data; setToken(data.token); showApp(data.user); await bootAuthed(); toast('Mirë se erdhe.'); }catch(err){ $('loginError').textContent=err.detail||JSON.stringify(err,null,2); } });
$('logoutBtn').onclick=async()=>{ try{await api('/api/auth/logout',{method:'POST'});}catch(e){} logoutLocal(); showLogin('Dole nga programi.'); };
els.companySwitch.onchange=async()=>{ selectedProfileId=els.companySwitch.value; localStorage.setItem('qenani_selected_profile_v6',selectedProfileId); renderProfiles(); await loadDashboard(); };
$('refreshDashboardBtn').onclick=()=>loadDashboard().catch(show);
$('refreshBtn').onclick=()=>loadProfiles().then(loadDashboard).catch(show);
$('healthBtn').onclick=async()=>{try{show(await api('/api/health')); toast('Serveri OK.');}catch(e){show(e);toast('Server gabim.','err')}};
$('loadInvoicesBtn').onclick=()=>loadInvoices().catch(show);
$('invoiceSearch').addEventListener('keydown',e=>{ if(e.key==='Enter') loadInvoices().catch(show); });
$('downloadForm').addEventListener('submit',e=>{ e.preventDefault(); downloadSelected(false); });
$('downloadWithItemsBtn').onclick=()=>downloadSelected(true);
$('clearResultBtn').onclick=()=>{ els.output.textContent='Gati.'; els.links.innerHTML='<span class="muted">Nuk ka ende file për shkarkim.</span>'; els.summary.innerHTML=''; };
$('loadImportsBtn').onclick=()=>loadImports().catch(show);
$('testCertBtn').onclick=()=>testCert().catch(show); $('testCertBtn2').onclick=()=>testCert().catch(show);
async function testCert(){ const p=selectedProfile(); if(!p){toast('Zgjidh ndërmarrje.','err');return;} const f=new FormData(); f.append('password',$('certPassword')?.value||''); const res=await postForm(`/api/profiles/${p.id}/test-cert`,f); show(res); toast('Testi përfundoi.'); }
$('profileForm').addEventListener('submit',async e=>{ e.preventDefault(); try{ const res=await postForm('/api/profiles',new FormData(e.currentTarget)); show(res); toast('Ndërmarrja u ruajt.'); e.currentTarget.reset(); $('environment').value='prod'; applyEnvDefaults(); selectedProfileId=String(res.id||''); await loadProfiles(); await loadDashboard(); }catch(err){show(err); toast(err.detail||'Nuk u ruajt.','err');} });
$('deleteCompanyBtn').onclick=async()=>{ const p=selectedProfile(); if(!p){toast('Nuk ka profil aktiv.','err');return;} if(!confirm(`Ta fshij profilin ${p.company_name}?`)) return; try{show(await api(`/api/profiles/${p.id}`,{method:'DELETE'})); selectedProfileId=''; await loadProfiles(); await loadDashboard(); toast('Profili u fshi.');}catch(e){show(e);toast('Nuk u fshi.','err')}};
$('parseXmlForm').addEventListener('submit',async e=>{ e.preventDefault(); const p=selectedProfile(); const f=new FormData(e.currentTarget); if(p) f.append('profile_id',p.id); try{toast('Duke parse-uar XML/ZIP.'); const res=await postForm('/api/parse-xml',f); show(res); await loadDashboard(); await loadImports(); toast('U ruajtën faturat nga XML.');}catch(err){show(err);toast(err.detail||'XML gabim.','err');} });

$('quickBooksForm')?.addEventListener('submit', async e=>{
  e.preventDefault();
  const p=selectedProfile();
  if(!p){ toast('Zgjidh një ndërmarrje për QuickBooks export.','err'); return; }
  const f=new FormData(e.currentTarget);
  const params=new URLSearchParams();
  params.set('profile_id', p.id);
  for(const [k,v] of f.entries()) if(v!==undefined && v!==null && String(v).trim()!=='') params.set(k, String(v));
  try{
    toast('Duke krijuar QuickBooks CSV/XLSX.');
    const res=await api(`/api/quickbooks/export?${params.toString()}`);
    show(res);
    toast('QuickBooks export u krijua.');
  }catch(err){ show(err); toast(err.detail||'QuickBooks export gaboi.','err'); }
});

$('loadUsersBtn').onclick=loadUsers;
async function loadUsers(){
  try{
    const data=await api('/api/users');
    window._lastUsers = data || [];
    $('usersList').innerHTML=(data||[]).map(u=>{
      const max = Number(u.max_profiles||0)===0 ? 'pa limit' : `${u.profile_count||0}/${u.max_profiles}`;
      const sub = `${u.subscription_plan||'trial'}${u.subscription_end?' deri '+u.subscription_end:''}${u.trial_until?' · trial '+u.trial_until:''}`;
      return `<div class="list-item user-row"><div><b>${esc(u.display_name||u.username)}</b><small>${esc(u.email||u.username)} · ${esc(u.auth_provider||'invited')} · ${esc(u.role)} · ndërmarrje: ${esc(max)} · ${esc(sub)} · ${u.last_login_at||'pa hyrje'}</small></div><div class="btn-row"><button class="btn light mini" data-edit-user="${u.id}">Modifiko</button><button class="btn light danger mini" data-del-user="${u.id}">Fshi</button><span class="badge ${u.is_active?'':'off'}">${u.is_active?'Aktiv':'Bllokuar'}</span></div></div>`;
    }).join('') || '<span class="muted">Nuk ka user.</span>';
    document.querySelectorAll('[data-edit-user]').forEach(b=>b.onclick=()=>editUser(Number(b.dataset.editUser)));
    document.querySelectorAll('[data-del-user]').forEach(b=>b.onclick=()=>deleteUser(Number(b.dataset.delUser)));
  }catch(e){ $('usersList').innerHTML='<span class="muted">Këtë rubrikë e sheh vetëm Rubin / owner.</span>'; show(e); }
}
function editUser(id){
  const u=(window._lastUsers||[]).find(x=>Number(x.id)===Number(id)); if(!u) return;
  const f=$('userForm');
  f.user_id.value=u.id||''; f.email.value=u.email||''; f.username.value=u.username||''; f.display_name.value=u.display_name||'';
  f.max_profiles.value=u.max_profiles??1; f.is_active.value=String(Boolean(u.is_active));
  f.subscription_plan.value=u.subscription_plan||'trial'; f.subscription_start.value=u.subscription_start||''; f.subscription_end.value=u.subscription_end||''; f.trial_until.value=u.trial_until||''; f.notes.value=u.notes||''; f.password.value='';
  toast('User-i u ngarkua për modifikim.');
}
async function deleteUser(id){
  const u=(window._lastUsers||[]).find(x=>Number(x.id)===Number(id)); if(!u) return;
  if(!confirm(`Ta fshij user-in ${u.email||u.username}? Do fshihen edhe ndërmarrjet/raportet e tij.`)) return;
  try{ show(await api(`/api/users/${id}`,{method:'DELETE'})); toast('User u fshi.'); await loadUsers(); }catch(e){ show(e); toast(e.detail||'Nuk u fshi user.','err'); }
}
$('clearUserFormBtn')?.addEventListener('click',()=>{ $('userForm').reset(); $('user_id').value=''; });
$('userForm').addEventListener('submit',async e=>{ e.preventDefault(); try{show(await postForm('/api/users',new FormData(e.currentTarget))); toast('User u ruajt / u aktivizua.'); e.currentTarget.reset(); await loadUsers();}catch(err){show(err);toast('Nuk u ruajt user.','err');} });
document.querySelectorAll('input[name="workMode"]').forEach(el=>el.addEventListener('change',()=>{document.querySelectorAll('.pill').forEach(p=>p.classList.remove('selected')); el.closest('.pill')?.classList.add('selected');}));

async function bootAuthed(){ setDefaultDates(); await loadDefaults(); await loadProfiles(); await loadDashboard(); }
async function boot(){
  initGoogleSignIn().catch(()=>{});
  if(!token){ showLogin(); return; }
  try{ const me=await api('/api/auth/me'); showApp(me.user); await bootAuthed(); }
  catch(e){ showLogin(e.detail||'Seanca ka skaduar.'); }
}
boot();
