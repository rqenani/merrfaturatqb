from __future__ import annotations

import uuid
import csv
import zipfile
from pathlib import Path
import os
import threading
import datetime as dt
import traceback
import html
from typing import Optional

import pandas as pd

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Header, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

try:
    from google.oauth2 import id_token as google_id_token
    from google.auth.transport import requests as google_requests
except Exception:  # google-auth missing or disabled
    google_id_token = None
    google_requests = None

from . import db
from .db import CERT_DIR
from .fiscalization_client import (
    DEFAULT_PROD_SERVICE,
    DEFAULT_PROD_WSDL,
    DEFAULT_TEST_SERVICE,
    DEFAULT_TEST_WSDL,
    fetch_invoices,
    parse_xml_upload_to_exports,
    test_certificate,
)
from .security import decrypt_text, encrypt_bytes, encrypt_text

BASE_DIR = Path(__file__).resolve().parents[1]
STATIC_DIR = BASE_DIR / "app" / "static"
EXPORT_DIR = Path(os.getenv("EXPORT_DIR", str(Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))) / "exports"))).resolve()

app = FastAPI(title="Qenani Fiscal Report Hub", version="6.3.5-reporthub-quickbooks-export")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
JOB_WORKERS = int(os.getenv("JOB_WORKERS", "1"))
JOB_SEMAPHORE = threading.Semaphore(max(1, JOB_WORKERS))

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_ALLOWED_EMAILS = {
    x.strip().lower()
    for x in os.getenv("GOOGLE_ALLOWED_EMAILS", "").replace(";", ",").split(",")
    if x.strip()
}
GOOGLE_ALLOW_ANY = os.getenv("GOOGLE_ALLOW_ANY", "true").strip().lower() in {"1", "true", "yes", "po", "on"}
GOOGLE_ALLOW_SELF_SIGNUP = os.getenv("GOOGLE_ALLOW_SELF_SIGNUP", "false").strip().lower() in {"1", "true", "yes", "po", "on"}


def _bearer_token(authorization: Optional[str]) -> str:
    if not authorization:
        return ""
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return authorization.strip()


def current_user(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    token = _bearer_token(authorization) or request.query_params.get("token") or ""
    user = db.get_user_by_session(token)
    if not user:
        raise HTTPException(status_code=401, detail="Duhet login me username dhe password.")
    return user


def form_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "po"}


def form_int(value, default=0) -> int:
    try:
        return int(value)
    except Exception:
        return default


@app.on_event("startup")
def startup() -> None:
    try:
        db.init_db()
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        print(f"STARTUP_WARNING: {exc}", flush=True)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/favicon.ico")
def favicon_ico():
    # SVG favicon works in modern browsers; this alias prevents 404 in older browser requests.
    return FileResponse(str(STATIC_DIR / "favicon.svg"), media_type="image/svg+xml")


@app.get("/api/health")
def health() -> dict:
    try:
        db.DATA_DIR.mkdir(parents=True, exist_ok=True)
        db.CERT_DIR.mkdir(parents=True, exist_ok=True)
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        db_status = "ok"
    except Exception as exc:
        db_status = f"warning: {exc}"
    return {
        "ok": True,
        "service": "qenani-fiscal-report-hub-v6-3-1",
        "storage": str(db.DATA_DIR),
        "exports": str(EXPORT_DIR),
        "db_status": db_status,
    }


@app.post("/api/auth/login")
def auth_login(username: str = Form(...), password: str = Form(...)) -> dict:
    db.init_db()
    result = db.login_user(username, password)
    if not result:
        raise HTTPException(status_code=401, detail="Username ose password i gabuar.")
    return {"ok": True, **result}


@app.get("/api/auth/google-config")
def google_config() -> dict:
    """Public config used by the login page to render Google Sign-In."""
    return {
        "enabled": bool(GOOGLE_CLIENT_ID),
        "client_id": GOOGLE_CLIENT_ID if GOOGLE_CLIENT_ID else "",
        "restricted": bool(GOOGLE_ALLOWED_EMAILS) and not GOOGLE_ALLOW_ANY,
        "controlled_users": not GOOGLE_ALLOW_SELF_SIGNUP,
    }


@app.post("/api/auth/google")
def auth_google(credential: str = Form(...)) -> dict:
    db.init_db()
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=400, detail="GOOGLE_CLIENT_ID nuk është vendosur në Railway Variables.")
    if google_id_token is None or google_requests is None:
        raise HTTPException(status_code=500, detail="Paketa google-auth mungon në server. Redeploy me requirements e V6.3.")
    try:
        payload = google_id_token.verify_oauth2_token(credential, google_requests.Request(), GOOGLE_CLIENT_ID)
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Google login nuk u verifikua: {exc}")

    email = str(payload.get("email") or "").strip().lower()
    email_verified = bool(payload.get("email_verified"))
    if not email or not email_verified:
        raise HTTPException(status_code=401, detail="Google account nuk ka email të verifikuar.")
    if GOOGLE_ALLOWED_EMAILS and not GOOGLE_ALLOW_ANY and email not in GOOGLE_ALLOWED_EMAILS:
        raise HTTPException(status_code=403, detail="Ky email nuk është i lejuar në këtë program.")
    try:
        result = db.login_google_user(
            google_sub=str(payload.get("sub") or ""),
            email=email,
            display_name=str(payload.get("name") or email),
            avatar_url=str(payload.get("picture") or ""),
            allow_create=GOOGLE_ALLOW_SELF_SIGNUP,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, **result}


@app.get("/api/auth/me")
def auth_me(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    return {"ok": True, "user": current_user(request, authorization)}




@app.get("/api/users/quota")
def api_user_quota(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    user = current_user(request, authorization)
    return {"ok": True, **db.user_quota(int(user["id"]))}

@app.post("/api/auth/logout")
def auth_logout(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    token = _bearer_token(authorization) or request.query_params.get("token") or ""
    db.logout_session(token)
    return {"ok": True}


@app.get("/api/users")
def api_list_users(request: Request, authorization: Optional[str] = Header(default=None)) -> list[dict]:
    user = current_user(request, authorization)
    if not db.user_is_owner(user):
        raise HTTPException(status_code=403, detail="Vetëm owner/admin mund të shikojë user-at.")
    return db.list_users()


@app.post("/api/users")
def api_save_user(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    user_id: int = Form(0),
    username: str = Form(""),
    email: str = Form(""),
    password: str = Form(""),
    display_name: str = Form(""),
    max_profiles: int = Form(1),
    is_active: str = Form("true"),
    subscription_plan: str = Form("trial"),
    subscription_start: str = Form(""),
    subscription_end: str = Form(""),
    trial_until: str = Form(""),
    notes: str = Form(""),
):
    user = current_user(request, authorization)
    if not db.user_is_owner(user):
        raise HTTPException(status_code=403, detail="Vetëm Rubin / super user mund të krijojë ose ndryshojë user-a.")
    try:
        saved_user_id = db.create_or_update_user(
            username=username or email,
            user_id=user_id or None,
            email=email,
            password=password,
            display_name=display_name,
            role="user",
            max_profiles=max_profiles,
            is_active=form_bool(is_active),
            created_by=int(user["id"]),
            subscription_plan=subscription_plan,
            subscription_start=subscription_start,
            subscription_end=subscription_end,
            trial_until=trial_until,
            notes=notes,
        )
        return {"ok": True, "id": saved_user_id, "message": "User u ruajt. Google hyn vetëm kur email-i është aktiv dhe brenda kontrollit të Rubin."}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/users/{target_user_id}")
def api_delete_user(target_user_id: int, request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    user = current_user(request, authorization)
    if not db.user_is_owner(user):
        raise HTTPException(status_code=403, detail="Vetëm Rubin / super user mund të fshijë user-a.")
    try:
        ok = db.delete_user(int(target_user_id), requester_id=int(user["id"]))
        if not ok:
            raise HTTPException(status_code=404, detail="User-i nuk u gjet.")
        return {"ok": True, "message": "User-i u fshi bashkë me ndërmarrjet/raportet e tij."}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/defaults")
def defaults(request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    current_user(request, authorization)
    return {
        "test": {"wsdl_url": DEFAULT_TEST_WSDL, "service_url": DEFAULT_TEST_SERVICE},
        "prod": {"wsdl_url": DEFAULT_PROD_WSDL, "service_url": DEFAULT_PROD_SERVICE},
    }


@app.get("/api/profiles")
def api_list_profiles(request: Request, authorization: Optional[str] = Header(default=None)) -> list[dict]:
    user = current_user(request, authorization)
    return db.list_profiles(int(user["id"]))


@app.post("/api/profiles")
async def api_create_profile(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    company_name: str = Form(...),
    nipt: str = Form(...),
    environment: str = Form("test"),
    wsdl_url: str = Form(""),
    service_url: str = Form(""),
    operator_code: str = Form(""),
    business_unit_code: str = Form(""),
    software_code: str = Form(""),
    password: str = Form(""),
    save_password: bool = Form(False),
    certificate: UploadFile = File(...),
):
    user = current_user(request, authorization)
    quota = db.user_quota(int(user["id"]))
    if not quota.get("can_add"):
        raise HTTPException(status_code=403, detail=f"Ky user ka arritur limitin e ndërmarrjeve: {quota.get('used_profiles')}/{quota.get('max_profiles')}. Kërkoja Rubin-it të rrisë limitin.")
    if not certificate.filename.lower().endswith((".p12", ".pfx")):
        raise HTTPException(status_code=400, detail="Ngarko vetem certifikate .p12 ose .pfx")
    environment = environment if environment in {"test", "prod"} else "test"
    if not wsdl_url:
        wsdl_url = DEFAULT_TEST_WSDL if environment == "test" else DEFAULT_PROD_WSDL
    if not service_url:
        service_url = DEFAULT_TEST_SERVICE if environment == "test" else DEFAULT_PROD_SERVICE

    cert_raw = await certificate.read()
    if not cert_raw:
        raise HTTPException(status_code=400, detail="Certifikata eshte bosh")

    CERT_DIR.mkdir(parents=True, exist_ok=True)
    encrypted = encrypt_bytes(cert_raw)
    safe_name = f"{uuid.uuid4().hex}_{certificate.filename}"
    cert_path = CERT_DIR / safe_name
    cert_path.write_bytes(encrypted)

    encrypted_password = encrypt_text(password) if save_password and password else None

    profile_id = db.create_profile(
        {
            "company_name": company_name.strip(),
            "nipt": nipt.strip().upper(),
            "environment": environment,
            "wsdl_url": wsdl_url.strip(),
            "service_url": service_url.strip(),
            "operator_code": operator_code.strip(),
            "business_unit_code": business_unit_code.strip(),
            "software_code": software_code.strip(),
            "certificate_filename": certificate.filename,
            "certificate_path": str(cert_path),
            "password_encrypted": encrypted_password,
        },
        user_id=int(user["id"]),
    )
    return {"ok": True, "id": profile_id, "quota": db.user_quota(int(user["id"]))}


@app.delete("/api/profiles/{profile_id}")
def api_delete_profile(profile_id: int, request: Request, authorization: Optional[str] = Header(default=None)):
    user = current_user(request, authorization)
    if not db.delete_profile(profile_id, int(user["id"])):
        raise HTTPException(status_code=404, detail="Profili nuk u gjet")
    return {"ok": True}


@app.post("/api/profiles/{profile_id}/test-cert")
def api_test_cert(profile_id: int, request: Request, authorization: Optional[str] = Header(default=None), password: str = Form("")):
    user = current_user(request, authorization)
    profile = db.get_profile(profile_id, int(user["id"]))
    if not profile:
        raise HTTPException(status_code=404, detail="Profili nuk u gjet")
    if not password:
        password = decrypt_text(profile.get("password_encrypted")) or ""
    if not password:
        raise HTTPException(status_code=400, detail="Vendos password-in e certifikates")
    try:
        return test_certificate(profile["certificate_path"], password)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/profiles/{profile_id}/download-invoices")
def api_download_invoices(
    profile_id: int,
    request: Request,
    authorization: Optional[str] = Header(default=None),
    date_from: str = Form(...),
    date_to: str = Form(...),
    direction: str = Form("ALL"),
    password: str = Form(""),
    dry_run: str = Form("false"),
    fetch_details: str = Form("false"),
    max_details: str = Form("0"),
    max_pages: str = Form("2000"),
):
    user = current_user(request, authorization)
    profile = db.get_profile(profile_id, int(user["id"]))
    if not profile:
        raise HTTPException(status_code=404, detail="Profili nuk u gjet")
    if not password:
        password = decrypt_text(profile.get("password_encrypted")) or ""
    if not password:
        raise HTTPException(status_code=400, detail="Vendos password-in e certifikates")
    direction = direction.upper()
    if direction not in {"SALES", "PURCHASES", "ALL"}:
        direction = "ALL"
    return _start_download_job(
        user_id=int(user["id"]),
        profile_id=int(profile_id),
        profile=profile,
        password=password,
        date_from=date_from,
        date_to=date_to,
        direction=direction,
        dry_run=form_bool(dry_run),
        fetch_details=form_bool(fetch_details),
        max_details=form_int(max_details, 0),
        max_pages=form_int(max_pages, 2000),
    )



def _strip_heavy_rows(obj):
    """Remove raw row arrays before returning job JSON to the browser."""
    if isinstance(obj, dict):
        obj.pop("summary_rows", None)
        obj.pop("item_detail_rows", None)
        for v in list(obj.values()):
            _strip_heavy_rows(v)
    elif isinstance(obj, list):
        for v in obj:
            _strip_heavy_rows(v)
    return obj



def _attach_item_descriptions_to_summary(summary_rows: list[dict], detail_rows: list[dict]) -> None:
    """Attach real item lines from FIC/XML detail rows to invoice headers.

    V6.3.4: the renderer must behave like the Excel items export:
    - one visual line per item;
    - unit of measure is preserved;
    - line VAT uses the item VAT amount, not the invoice total VAT;
    - invoice-level totals stay only in totals box.
    """
    by_fic: dict[str, list[dict]] = {}

    def pick(d: dict, *keys: str):
        for k in keys:
            v = d.get(k)
            if v not in (None, ""):
                return v
        return ""

    for item in detail_rows or []:
        fic = str(pick(item, "FIC", "Fatura_FIC")).strip()
        if not fic:
            continue
        # Keep both friendly Excel columns and technical XML columns. The
        # renderer chooses item-specific values first and ignores invoice totals
        # when computing line VAT.
        line = {
            "Nr": pick(item, "Artikull_Rreshti", "Rreshti", "Line", "LineNo"),
            "Artikulli": pick(item, "Artikulli", "Pershkrimi", "Item_Description", "Item_Name", "Artikull_N", "N"),
            "Kodi_Artikullit": pick(item, "Kodi_Artikullit", "Artikull_C", "Artikull_Code", "Code"),
            "Njesia": pick(item, "Njesia", "Artikull_U", "Artikull_Unit", "Unit"),
            "Sasia": pick(item, "Sasia", "Artikull_Q", "Artikull_Qty", "Quantity") or 1,
            "Cmimi_pa_TVSH": pick(item, "Cmimi_pa_TVSH_ALL", "Cmimi_pa_TVSH", "Artikull_UPB", "UnitPriceBeforeVAT"),
            "Cmimi_me_TVSH": pick(item, "Cmimi_me_TVSH_ALL", "Cmimi_me_TVSH", "Artikull_UPA", "UnitPriceAfterVAT"),
            "Vlera_pa_TVSH": pick(item, "Vlera_pa_TVSH_ALL", "Vlera_pa_TVSH", "Artikull_PB", "Artikull_PriceBefVAT", "Artikull_PriceBeforeVAT", "Artikull_Amount", "Artikull_TaxFreeAmt", "Artikull_ExemptFromVAT"),
            "Norma_TVSH": pick(item, "Norma_TVSH", "Artikull_VR", "Artikull_VATRate", "VATRate"),
            # IMPORTANT: prefer technical item VAT first. Friendly TVSH may be
            # contaminated by invoice SameTax/Fatura_TotVATAmt in some purchase XMLs.
            "TVSH": pick(item, "Artikull_VA", "Artikull_VATAmt", "Artikull_TaxAmt", "Artikull_VATAmount", "TaxAmt", "TVSH_ALL", "TVSH"),
            "Vlera_me_TVSH": pick(item, "Vlera_me_TVSH_ALL", "Vlera_me_TVSH", "Artikull_PA", "Artikull_TotPrice", "Artikull_GrossAmount", "GrossAmount"),
            "Tipi_TVSH": pick(item, "Tipi_TVSH", "Perjashtimi_TVSH", "Artikull_EX"),
            "Monedha": pick(item, "Monedha", "Currency_Code"),
            "Kursi": pick(item, "Kursi", "Currency_ExRate"),
            "_Fatura_TotVATAmt": pick(item, "Fatura_TotVATAmt"),
            "_Fatura_TotPriceWoVAT": pick(item, "Fatura_TotPriceWoVAT"),
            "_Fatura_TotPrice": pick(item, "Fatura_TotPrice", "Totali"),
        }
        if not str(line.get("Artikulli") or "").strip() and not str(line.get("Kodi_Artikullit") or "").strip():
            continue
        by_fic.setdefault(fic, []).append(line)

    for row in summary_rows or []:
        fic = str(row.get("FIC") or row.get("Fatura_FIC") or "").strip()
        items = by_fic.get(fic) or []
        if not items:
            continue
        descs = []
        for it in items:
            d = str(it.get("Artikulli") or it.get("Kodi_Artikullit") or "").strip()
            if d and d not in descs:
                descs.append(d)
        compact = " / ".join(descs[:4])
        if len(descs) > 4:
            compact += f" +{len(descs)-4} artikuj të tjerë"
        row["Pershkrimi_Fatures"] = compact
        row["Artikujt_Pershkrim"] = compact
        row["Artikuj_Render"] = items[:800]
        row["Items_Count"] = str(len(items))

def _store_fetch_result(user_id: int, profile_id: int, batch_id: int, result: dict, fallback_direction: str) -> tuple[int, int]:
    """Persist parsed fiscal rows as Invoices/Bills inside the V6 ledger."""
    saved = 0
    item_rows = 0
    if not isinstance(result, dict):
        return 0, 0
    if isinstance(result.get("results"), list):
        for child in result["results"]:
            s, i = _store_fetch_result(user_id, profile_id, batch_id, child, child.get("direction") or fallback_direction)
            saved += s; item_rows += i
        return saved, item_rows
    rows = result.get("summary_rows") or []
    detail_rows = result.get("item_detail_rows") or []
    if rows and detail_rows:
        _attach_item_descriptions_to_summary(rows, detail_rows)
    if rows:
        saved += db.upsert_invoice_rows(user_id, profile_id, batch_id, result.get("direction") or fallback_direction, rows)
    item_rows += int(result.get("item_rows") or len(detail_rows or []) or 0)
    return saved, item_rows


def _set_job(job_id: str, **values) -> None:
    with JOBS_LOCK:
        job = JOBS.setdefault(job_id, {})
        job.update(values)
        job["updated_at"] = dt.datetime.utcnow().isoformat() + "Z"


def _start_download_job(*, user_id: int, profile_id: int, profile: dict, password: str, date_from: str, date_to: str, direction: str, dry_run: bool, fetch_details: bool, max_details: int, max_pages: int) -> dict:
    """Start a background import and return immediately.

    V6.1: every SelfCare import uses background jobs so Railway/browser request
    timeouts never break reporting. One worker by default avoids multiple massive
    imports overloading Tatimet or the Railway container.
    """
    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {
            "job_id": job_id,
            "user_id": int(user_id),
            "status": "queued",
            "stage": "Në radhë – punon në background, pa timeout të browserit",
            "progress": 0,
            "created_at": dt.datetime.utcnow().isoformat() + "Z",
            "updated_at": dt.datetime.utcnow().isoformat() + "Z",
        }
    t = threading.Thread(
        target=_run_download_job,
        kwargs={
            "job_id": job_id,
            "user_id": int(user_id),
            "profile_id": int(profile_id),
            "profile": profile,
            "password": password,
            "date_from": date_from,
            "date_to": date_to,
            "direction": direction,
            "dry_run": dry_run,
            "fetch_details": fetch_details,
            "max_details": max_details,
            "max_pages": max_pages,
        },
        daemon=True,
    )
    t.start()
    return {
        "ok": True,
        "async": True,
        "job_id": job_id,
        "status": "queued",
        "message": "Importi nisi në background. Mos e mbajmë kërkesën HTTP hapur; kështu shmangim 'Përgjigje jo JSON' dhe timeout në Railway/browser.",
    }


def _run_download_job(job_id: str, *, user_id: int, profile_id: int, profile: dict, password: str, date_from: str, date_to: str, direction: str, dry_run: bool, fetch_details: bool, max_details: int, max_pages: int) -> None:
    acquired = JOB_SEMAPHORE.acquire(blocking=True)
    batch_id = None
    try:
        _set_job(job_id, status="running", stage="Duke marrë XML nga Tatimet", progress=5, workers=JOB_WORKERS)
        batch_id = db.create_import_batch(user_id, profile_id, direction, source="selfcare", date_from=date_from, date_to=date_to)

        def _progress(ev: dict) -> None:
            phase = ev.get("phase")
            direction_now = ev.get("direction") or direction
            if phase == "xml_pages":
                page = int(ev.get("page") or 0)
                rows_total = int(ev.get("rows_total") or 0)
                progress = min(82, 8 + page * 2)
                _set_job(
                    job_id,
                    status="running",
                    stage=f"{direction_now}: XML faqe {page} · {rows_total} fatura deri tani",
                    progress=progress,
                    pages_done=ev.get("pages_done"),
                    rows_so_far=rows_total,
                )
            elif phase == "fic_details":
                checked = int(ev.get("details_checked") or 0)
                total = int(ev.get("details_total") or 0)
                pct = int((checked / total) * 12) if total else 0
                _set_job(
                    job_id,
                    status="running",
                    stage=f"{direction_now}: detaje FIC {checked}/{total}",
                    progress=min(94, 82 + pct),
                    details_checked=checked,
                    details_total=total,
                    item_rows_so_far=ev.get("item_rows_total"),
                )

        result = fetch_invoices(
            profile=profile,
            password=password,
            date_from=date_from,
            date_to=date_to,
            direction=direction,
            dry_run=dry_run,
            fetch_details=fetch_details,
            max_details=max_details,
            max_pages=max_pages,
            include_rows=True,
            progress_cb=_progress,
        )
        _set_job(job_id, status="running", stage="Duke ruajtur Invoices/Bills në program", progress=95)
        saved_rows, saved_items = _store_fetch_result(user_id, profile_id, batch_id, result, direction)
        db.finish_import_batch(batch_id, status="done", rows_count=saved_rows, item_rows_count=saved_items, exports=result.get("exports") or {}, message=result.get("message", ""))
        clean = _strip_heavy_rows(result)
        clean["ledger_saved"] = saved_rows
        clean["import_batch_id"] = batch_id
        clean["timeout_safe"] = True
        _set_job(job_id, status="done", stage="Mbaroi", progress=100, result=clean)
    except Exception as exc:
        if batch_id:
            db.finish_import_batch(batch_id, status="error", message=str(exc))
        _set_job(job_id, status="error", stage="Gabim", progress=100, error=str(exc), traceback=traceback.format_exc()[-4000:])
    finally:
        if acquired:
            JOB_SEMAPHORE.release()

@app.post("/api/profiles/{profile_id}/download-invoices-job")
def api_download_invoices_job(
    profile_id: int,
    request: Request,
    authorization: Optional[str] = Header(default=None),
    date_from: str = Form(...),
    date_to: str = Form(...),
    direction: str = Form("ALL"),
    password: str = Form(""),
    dry_run: str = Form("false"),
    fetch_details: str = Form("false"),
    max_details: str = Form("0"),
    max_pages: str = Form("2000"),
):
    user = current_user(request, authorization)
    profile = db.get_profile(profile_id, int(user["id"]))
    if not profile:
        raise HTTPException(status_code=404, detail="Profili nuk u gjet")
    if not password:
        password = decrypt_text(profile.get("password_encrypted")) or ""
    if not password:
        raise HTTPException(status_code=400, detail="Vendos password-in e certifikates")
    direction = direction.upper()
    if direction not in {"SALES", "PURCHASES", "ALL"}:
        direction = "ALL"
    return _start_download_job(
        user_id=int(user["id"]),
        profile_id=int(profile_id),
        profile=profile,
        password=password,
        date_from=date_from,
        date_to=date_to,
        direction=direction,
        dry_run=form_bool(dry_run),
        fetch_details=form_bool(fetch_details),
        max_details=form_int(max_details, 0),
        max_pages=form_int(max_pages, 2000),
    )

@app.get("/api/jobs/{job_id}")
def api_job_status(job_id: str, request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    user = current_user(request, authorization)
    with JOBS_LOCK:
        job = dict(JOBS.get(job_id) or {})
    if not job:
        raise HTTPException(status_code=404, detail="Job nuk u gjet ose serveri është rifilluar.")
    if int(job.get("user_id", -1)) != int(user["id"]):
        raise HTTPException(status_code=403, detail="Ky job nuk i përket këtij user-i.")
    return job


@app.post("/api/parse-xml")
async def api_parse_xml(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    direction: str = Form("PURCHASES"),
    profile_id: int = Form(0),
    file: UploadFile = File(...),
):
    user = current_user(request, authorization)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="File është bosh.")
    try:
        result = parse_xml_upload_to_exports(raw, file.filename or "uploaded.xml", direction=direction, include_rows=True)
        saved = 0
        if profile_id:
            profile = db.get_profile(profile_id, int(user["id"]))
            if not profile:
                raise HTTPException(status_code=404, detail="Profili nuk u gjet")
            batch_id = db.create_import_batch(int(user["id"]), int(profile_id), direction.upper(), source="xml_upload")
            saved, item_rows = _store_fetch_result(int(user["id"]), int(profile_id), batch_id, result, direction.upper())
            db.finish_import_batch(batch_id, status="done", rows_count=saved, item_rows_count=item_rows, exports=result.get("exports") or {}, message=result.get("message", ""))
            result["ledger_saved"] = saved
            result["import_batch_id"] = batch_id
        return _strip_heavy_rows(result)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))




def _fmt_money(value) -> str:
    try:
        x = float(value or 0)
        return f"{x:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    except Exception:
        return html.escape(str(value or "0"))


def _h(value) -> str:
    return html.escape(str(value or ""))


def _raw_first(d: dict, *keys: str):
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return ""


def _num(value):
    try:
        if value is None or value == "":
            return None
        return float(str(value).replace(" ", "").replace(",", "."))
    except Exception:
        return None


def _first_num(d: dict, keys: list[str]):
    for k in keys:
        n = _num(d.get(k))
        if n is not None:
            return n
    return None


def _line_amounts(it: dict) -> dict:
    """Calculate one item line like the Excel export.

    VAT is always line VAT. If invoice-level VAT leaked into a zero item line,
    it is ignored and recalculated from net/gross where possible.
    """
    qty = _first_num(it, ["Sasia", "Artikull_Q", "Artikull_Qty", "Quantity"]) or 1.0
    unit_price = _first_num(it, ["Cmimi_pa_TVSH_ALL", "Cmimi_pa_TVSH", "Artikull_UPB", "UnitPriceBeforeVAT"])
    net = _first_num(it, ["Vlera_pa_TVSH_ALL", "Vlera_pa_TVSH", "Artikull_PB", "Artikull_PriceBefVAT", "Artikull_PriceBeforeVAT", "Artikull_Amount", "Artikull_TaxFreeAmt", "Artikull_ExemptFromVAT"])
    gross = _first_num(it, ["Vlera_me_TVSH_ALL", "Vlera_me_TVSH", "Artikull_PA", "Artikull_TotPrice", "Artikull_GrossAmount", "GrossAmount"])
    # Technical item VAT first. Do not use Fatura_TotVATAmt for item lines.
    vat = _first_num(it, ["Artikull_VA", "Artikull_VATAmt", "Artikull_TaxAmt", "Artikull_VATAmount", "TaxAmt"])
    rate = _first_num(it, ["Norma_TVSH", "Artikull_VR", "Artikull_VATRate", "VATRate"])

    if net is None and gross is not None and vat is not None:
        net = gross - vat
    if gross is None and net is not None and vat is not None:
        gross = net + vat
    if vat is None and net is not None and gross is not None:
        vat = gross - net

    # If a zero line has inherited the invoice VAT, force it back to zero.
    if (net is None or abs(net) < 0.000001) and (gross is None or abs(gross) < 0.000001):
        vat = 0.0
        net = 0.0 if net is None else net
        gross = 0.0 if gross is None else gross

    if unit_price is None and net is not None and qty:
        unit_price = net / qty
    if net is None:
        net = 0.0
    if vat is None:
        vat = 0.0
    if gross is None:
        gross = net + vat
    if unit_price is None:
        unit_price = 0.0
    return {"qty": qty, "unit_price": unit_price, "net": net, "vat": vat, "gross": gross, "vat_rate": rate}


def _invoice_totals(inv: dict) -> tuple[float, float, float]:
    """Return net, VAT, total for renderer totals box.

    For purchases, XML often has Fatura_TotPriceWoVAT while TaxFreeAmt can be 0.
    We prefer the invoice net field, then sum item lines, then total-vat.
    """
    raw = inv.get("raw") or {}
    total = _num(inv.get("total_all"))
    vat = _num(inv.get("vat_amount")) or _num(inv.get("vat_all")) or _num(raw.get("Fatura_TotVATAmt"))
    net = _num(inv.get("net_amount")) or _num(inv.get("tax_free_all")) or _num(raw.get("Fatura_TotPriceWoVAT")) or _num(raw.get("Totali_pa_TVSH"))
    items = _invoice_render_items(inv) if "_totals_guard" not in raw else []
    if items:
        sum_net = sum(_num(x.get("net")) or 0 for x in items)
        sum_vat = sum(_num(x.get("vat")) or 0 for x in items)
        sum_gross = sum(_num(x.get("gross")) or 0 for x in items)
        # Use item sums only when they carry meaningful values.
        if abs(sum_net) > 0.000001:
            net = sum_net
        if abs(sum_vat) > 0.000001:
            vat = sum_vat
        if abs(sum_gross) > 0.000001 and (total is None or abs(total) < 0.000001):
            total = sum_gross
    if total is None:
        total = _num(raw.get("Fatura_TotPrice")) or 0.0
    if vat is None:
        vat = 0.0
    if net is None:
        net = total - vat
    return float(net or 0), float(vat or 0), float(total or 0)


def _invoice_render_items(inv: dict) -> list[dict]:
    raw = inv.get("raw") or {}
    items = raw.get("Artikuj_Render") or raw.get("items") or raw.get("ItemRows") or []
    if isinstance(items, list) and items:
        out: list[dict] = []
        for idx, it in enumerate(items, start=1):
            if not isinstance(it, dict):
                continue
            amt = _line_amounts(it)
            out.append({
                "nr": _raw_first(it, "Nr", "Artikull_Rreshti", "Rreshti") or idx,
                "desc": _raw_first(it, "Artikulli", "Pershkrimi", "Item_Description", "Item_Name", "Artikull_N", "N"),
                "code": _raw_first(it, "Kodi_Artikullit", "Artikull_C", "Artikull_Code", "Code"),
                "unit": _raw_first(it, "Njesia", "Artikull_U", "Artikull_Unit", "Unit"),
                "qty": amt["qty"],
                "unit_price": amt["unit_price"],
                "net": amt["net"],
                "vat_rate": amt["vat_rate"] if amt["vat_rate"] is not None else _raw_first(it, "Norma_TVSH", "Artikull_VR", "VATRate"),
                "vat": amt["vat"],
                "gross": amt["gross"],
            })
        if out:
            return out
    net, vat, total = _invoice_totals({**inv, "raw": {**raw, "_totals_guard": True}})
    return [{
        "nr": 1,
        "desc": _invoice_description(inv),
        "code": "",
        "unit": "",
        "qty": 1,
        "unit_price": net,
        "net": net,
        "vat_rate": "",
        "vat": vat,
        "gross": total,
    }]


def _invoice_lines_html(inv: dict) -> str:
    rows = []
    for it in _invoice_render_items(inv):
        desc = _h(it.get("desc") or "—")
        code = _h(it.get("code") or "")
        if code:
            desc += f'<div class="muted small">Kodi: {code}</div>'
        vat_label = _h(it.get("vat_rate") or "")
        if vat_label:
            vat_label = f'<div class="muted small">Norma: {vat_label}%</div>'
        rows.append(
            "<tr>"
            f"<td>{_h(it.get('nr') or '')}</td>"
            f"<td>{desc}</td>"
            f"<td class='right'>{_h(it.get('unit') or '—')}</td>"
            f"<td class='right'>{_fmt_money(it.get('qty') or 0)}</td>"
            f"<td class='right'>{_fmt_money(it.get('unit_price') or 0)}</td>"
            f"<td class='right'>{_fmt_money(it.get('net') or 0)}</td>"
            f"<td class='right'>{_fmt_money(it.get('vat') or 0)}{vat_label}</td>"
            f"<td class='right'>{_fmt_money(it.get('gross') or 0)}</td>"
            "</tr>"
        )
    return "".join(rows)



def _invoice_description(inv: dict) -> str:
    """Return the best human description for the rendered invoice line.

    Priority:
    1) real item/description fields captured from XML/FIC detail rows;
    2) service period hint when the summary XML has SupplyDateOrPeriod;
    3) clean accounting fallback based on direction and counterparty.

    This keeps the renderer simple: we are not creating/fiscalizing a new
    invoice, only giving a readable label to imported XML/SelfCare documents.
    """
    raw = inv.get("raw") or {}
    candidates = [
        raw.get("Pershkrimi_Fatures"),
        raw.get("Artikujt_Pershkrim"),
        raw.get("Artikulli"),
        raw.get("Pershkrimi"),
        raw.get("Item_Description"),
        raw.get("Item_Name"),
        raw.get("I@N"),
        raw.get("I@Name"),
    ]
    for c in candidates:
        txt = str(c or "").strip()
        if txt:
            return txt[:500]

    start = str(inv.get("service_start") or "").strip()
    end = str(inv.get("service_end") or "").strip()
    if start or end:
        if start and end:
            return f"Shërbim / furnizim për periudhën {start} – {end}"
        return f"Shërbim / furnizim për periudhën {start or end}"

    is_sales = str(inv.get("direction") or "").upper() == "SALES"
    if is_sales:
        party = str(inv.get("buyer_name") or "").strip()
        return f"Faturë shitje për {party}" if party else "Faturë shitje e importuar nga XML/SelfCare"
    party = str(inv.get("seller_name") or "").strip()
    return f"Faturë blerje nga {party}" if party else "Faturë blerje e importuar nga XML/SelfCare"

def _invoice_print_html(inv: dict) -> str:
    """Printable, read-only invoice/bill renderer.

    This DOES NOT create, sign, fiscalize, or submit anything to Tatimet.
    It only reconstructs a clean visual invoice from XML/SelfCare data that
    already exists in the local database.
    """
    is_sales = str(inv.get("direction") or "").upper() == "SALES"
    doc_title = "FATURË SHITJE / INVOICE" if is_sales else "FATURË BLERJE / BILL"
    party_label = "Klient" if is_sales else "Furnitor"
    net, vat, total = _invoice_totals(inv)
    currency = inv.get("currency") or "ALL"
    rate = inv.get("exchange_rate") or 1
    total_currency = inv.get("total_currency") or ""
    service_period = "—"
    if inv.get("has_service_period"):
        service_period = f"{_h(inv.get('service_start'))} – {_h(inv.get('service_end'))}"
    badge = "Korrigjuese" if inv.get("is_corrective") else "Nga XML / SelfCare"
    raw = inv.get("raw") or {}
    line_desc = _invoice_description(inv)
    original_currency_row = ""
    if inv.get("has_currency"):
        original_currency_row = f'<tr><td>Totali në monedhë</td><td class="right">{_fmt_money(total_currency)} {_h(currency)}</td></tr>'
    return f"""<!doctype html>
<html lang="sq">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_h(doc_title)} {_h(inv.get('invoice_no'))}</title>
<style>
:root{{--ink:#10231f;--muted:#66756f;--line:#dfe7e2;--green:#128a28;--bg:#f5f7f6}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);font-family:Inter,Segoe UI,Arial,sans-serif;color:var(--ink)}}
.toolbar{{position:sticky;top:0;background:rgba(255,255,255,.92);backdrop-filter:blur(14px);border-bottom:1px solid var(--line);padding:12px 20px;display:flex;justify-content:space-between;gap:12px;z-index:3}}
.btn{{border:0;border-radius:999px;padding:11px 16px;font-weight:800;cursor:pointer;background:#10231f;color:#fff}} .btn.light{{background:#fff;color:#10231f;border:1px solid var(--line)}}
.page{{width:min(920px,calc(100% - 28px));margin:22px auto;background:#fff;border:1px solid var(--line);border-radius:26px;box-shadow:0 20px 60px rgba(16,35,31,.10);padding:34px}}
.top{{display:flex;justify-content:space-between;gap:26px;align-items:flex-start;border-bottom:2px solid #eef3ef;padding-bottom:24px}}
.brand h1{{margin:0;font-size:28px;letter-spacing:-.02em}} .brand p,.muted{{color:var(--muted);margin:7px 0 0;line-height:1.45}}
.docbox{{text-align:right}} .docbox h2{{font-size:22px;margin:0 0 8px}} .badge{{display:inline-block;border-radius:999px;background:#e9f8ed;color:#116722;padding:6px 10px;font-weight:900;font-size:12px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:24px}} .panel{{border:1px solid var(--line);border-radius:18px;padding:16px;background:#fbfdfc}}
.panel b{{display:block;margin-bottom:6px}} .meta{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:22px 0}} .meta div{{border:1px solid var(--line);border-radius:16px;padding:12px;background:#fff}} .meta span{{display:block;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.08em;font-weight:900;margin-bottom:5px}}
table{{width:100%;border-collapse:collapse;margin-top:18px}} th,td{{padding:12px;border-bottom:1px solid var(--line);text-align:left}} th{{background:#f6faf8;color:#3d514c;font-size:12px;text-transform:uppercase;letter-spacing:.07em}} .right{{text-align:right;font-variant-numeric:tabular-nums}}
.totals{{width:min(390px,100%);margin:22px 0 0 auto;border:1px solid var(--line);border-radius:18px;overflow:hidden}} .totals table{{margin:0}} .totals tr:last-child td{{font-size:20px;font-weight:950;background:#10231f;color:#fff}}
.small{{font-size:11px;margin-top:4px}} .fic{{margin-top:24px;border:1px dashed #b8c7c0;border-radius:18px;padding:14px;background:#fbfdfc;word-break:break-all}} .foot{{margin-top:28px;color:var(--muted);font-size:12px;line-height:1.55}}
@media(max-width:720px){{.top,.grid,.meta{{grid-template-columns:1fr;display:grid}}.docbox{{text-align:left}}.page{{padding:20px;border-radius:18px}}}}
@media print{{body{{background:#fff}}.toolbar{{display:none}}.page{{width:100%;margin:0;border:0;box-shadow:none;border-radius:0}}}}
</style>
</head>
<body>
<div class="toolbar"><button class="btn light" onclick="history.back()">← Kthehu</button><div><button class="btn" onclick="window.print()">Printo / Ruaj PDF</button></div></div>
<main class="page">
  <section class="top">
    <div class="brand"><h1>{_h(inv.get('seller_name') if is_sales else inv.get('buyer_name'))}</h1><p>NIPT: {_h(inv.get('seller_nipt') if is_sales else inv.get('buyer_nipt'))}</p><p class="muted">Dokument i rindërtuar nga XML/SelfCare. Nuk është faturë e re dhe nuk kryen fiskalizim.</p></div>
    <div class="docbox"><h2>{_h(doc_title)}</h2><div class="badge">{_h(badge)}</div><p><b>Nr:</b> {_h(inv.get('invoice_no'))}</p><p><b>Datë:</b> {_h(inv.get('invoice_date'))}</p></div>
  </section>
  <section class="grid">
    <div class="panel"><b>Shitësi</b><div>{_h(inv.get('seller_name'))}</div><div class="muted">NIPT: {_h(inv.get('seller_nipt'))}</div></div>
    <div class="panel"><b>Blerësi / {party_label}</b><div>{_h(inv.get('buyer_name'))}</div><div class="muted">NIPT: {_h(inv.get('buyer_nipt'))}</div></div>
  </section>
  <section class="meta">
    <div><span>FIC</span>{_h(inv.get('fic')) or '—'}</div>
    <div><span>IIC</span>{_h(inv.get('iic')) or '—'}</div>
    <div><span>Monedha</span>{_h(currency)} @ {_fmt_money(rate)}</div>
    <div><span>Periudha shërbimit</span>{service_period}</div>
    <div><span>Muaji shërbimit</span>{_h(inv.get('service_month')) or '—'}</div>
    <div><span>Lloji</span>{_h(inv.get('type_of_invoice')) or '—'}</div>
  </section>
  <table>
    <thead><tr><th>#</th><th>Përshkrimi</th><th class="right">Njësia</th><th class="right">Sasia</th><th class="right">Çmimi pa TVSH</th><th class="right">Vlera pa TVSH</th><th class="right">TVSH</th><th class="right">Vlera me TVSH</th></tr></thead>
    <tbody>{_invoice_lines_html(inv)}</tbody>
  </table>
  <div class="totals"><table>
    <tr><td>Vlera pa TVSH</td><td class="right">{_fmt_money(net)} ALL</td></tr>
    <tr><td>TVSH</td><td class="right">{_fmt_money(vat)} ALL</td></tr>
    {original_currency_row}
    <tr><td>Totali</td><td class="right">{_fmt_money(total)} ALL</td></tr>
  </table></div>
  <div class="fic"><b>Identifikues fiskalë</b><br/>FIC: {_h(inv.get('fic')) or '—'}<br/>IIC: {_h(inv.get('iic')) or '—'}</div>
  <p class="foot">Ky dokument është pamje/renderer i faturës së importuar nga XML/SelfCare. Nuk ka nënshkrim të ri, nuk dërgohet në Tatime dhe nuk zëvendëson XML-në origjinale. Përdoret për kontroll, printim, arkiv dhe punë kontabël.</p>
</main>
</body>
</html>"""

# -----------------------------
# V6.3.5 QuickBooks export
# -----------------------------

def _qb_date(value: str) -> str:
    """Return a date string that QuickBooks can map by choosing YYYY-MM-DD / ISO style."""
    value = str(value or "").strip()
    if len(value) >= 10:
        return value[:10]
    return value


def _qb_pick_raw(inv: dict, *keys: str) -> str:
    raw = inv.get("raw") or {}
    for k in keys:
        v = raw.get(k)
        if v not in (None, ""):
            return str(v)
    for k in keys:
        v = inv.get(k)
        if v not in (None, ""):
            return str(v)
    return ""


def _qb_due_date(inv: dict) -> str:
    return _qb_date(_qb_pick_raw(inv, "Fatura_PayDeadline", "PayDeadline", "DueDate", "Afati_Pageses") or inv.get("invoice_date") or "")


def _qb_party(inv: dict) -> str:
    # QuickBooks matches by display name. Add NIPT in parentheses so Albanian duplicates are easier to distinguish.
    name = str(inv.get("party_name") or "").strip()
    nipt = str(inv.get("party_nipt") or "").strip()
    if name and nipt:
        return f"{name} ({nipt})"
    return name or nipt or "Pa emer"


def _qb_invoice_no(inv: dict) -> str:
    no = str(inv.get("invoice_no") or "").strip()
    fic = str(inv.get("fic") or "").strip()
    return no or (fic[:12] if fic else str(inv.get("id") or ""))


def _qb_tax_code(line: dict) -> str:
    rate = _num(line.get("vat_rate"))
    vat = _num(line.get("vat")) or 0.0
    net = _num(line.get("net")) or 0.0
    desc = str(line.get("desc") or "").upper()
    if rate is not None and abs(rate) > 0.000001:
        return f"VAT{rate:g}".replace(".", "_")
    if abs(vat) > 0.000001:
        return "VAT"
    if "TAX_FREE" in desc or "EXEMPT" in desc:
        return "EXEMPT"
    if abs(net) > 0.000001:
        return "NO VAT"
    return "NO VAT"


def _qb_line_desc(inv: dict, line: dict) -> str:
    desc = str(line.get("desc") or "").strip() or _invoice_description(inv)
    unit = str(line.get("unit") or "").strip()
    code = str(line.get("code") or "").strip()
    bits = [desc]
    if code:
        bits.append(f"Kodi: {code}")
    if unit:
        bits.append(f"Njësia: {unit}")
    if inv.get("service_start") or inv.get("service_end"):
        bits.append(f"Periudha: {inv.get('service_start') or ''} - {inv.get('service_end') or ''}")
    return " | ".join(bits)[:1000]


def _quickbooks_rows_for_invoice(inv: dict, *, default_account: str = "Purchases", default_product_service: str = "Services") -> list[dict]:
    direction = str(inv.get("direction") or "").upper()
    lines = _invoice_render_items(inv)
    out: list[dict] = []
    for line in lines:
        qty = _num(line.get("qty")) or 1.0
        rate = _num(line.get("unit_price")) or 0.0
        net = _num(line.get("net")) or 0.0
        vat = _num(line.get("vat")) or 0.0
        gross = _num(line.get("gross")) or (net + vat)
        common = {
            "Source FIC": inv.get("fic") or "",
            "Source IIC": inv.get("iic") or "",
            "Source NIPT": inv.get("party_nipt") or "",
            "Currency": inv.get("currency") or "ALL",
            "Exchange Rate": inv.get("exchange_rate") or 1,
            "Service Start": inv.get("service_start") or "",
            "Service End": inv.get("service_end") or "",
            "Service Month": inv.get("service_month") or "",
            "VAT Amount": vat,
            "Gross Amount": gross,
        }
        if direction == "PURCHASES":
            out.append({
                "Bill no.": _qb_invoice_no(inv),
                "Supplier": _qb_party(inv),
                "Bill Date": _qb_date(inv.get("invoice_date") or ""),
                "Due Date": _qb_due_date(inv),
                "Account": default_account or "Purchases",
                "Line Description": _qb_line_desc(inv, line),
                "Line Amount": net,
                "Line Tax Code": _qb_tax_code(line),
                **common,
            })
        else:
            product = str(line.get("code") or "").strip() or default_product_service or "Services"
            out.append({
                "Invoice number": _qb_invoice_no(inv),
                "Customer": _qb_party(inv),
                "Invoice date": _qb_date(inv.get("invoice_date") or ""),
                "Due date": _qb_due_date(inv),
                "Product/Service": product,
                "Item description": _qb_line_desc(inv, line),
                "Item quantity": qty,
                "Item rate": rate,
                "Item amount": net,
                "Item tax code": _qb_tax_code(line),
                **common,
            })
    return out


def _quickbooks_export_files(*, user_id: int, profile_id: int | None, direction: str, date_from: str, date_to: str, default_account: str, default_product_service: str) -> dict:
    direction = (direction or "ALL").upper()
    if direction not in {"SALES", "PURCHASES", "ALL"}:
        direction = "ALL"
    rows = db.list_invoices_for_export(user_id, profile_id or None, "" if direction == "ALL" else direction, date_from, date_to)
    sales_rows: list[dict] = []
    bill_rows: list[dict] = []
    skipped_negative = 0
    for inv in rows:
        total = _num(inv.get("total_all")) or 0.0
        # QuickBooks native import does not accept negative charges/credit notes in these flows.
        # Keep them out and tell the user; they remain in our normal Excel reports.
        if total < 0:
            skipped_negative += 1
            continue
        qb_rows = _quickbooks_rows_for_invoice(inv, default_account=default_account, default_product_service=default_product_service)
        if str(inv.get("direction") or "").upper() == "PURCHASES":
            bill_rows.extend(qb_rows)
        else:
            sales_rows.extend(qb_rows)

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    prefix_parts = ["quickbooks"]
    if profile_id:
        try:
            p = db.get_profile(int(profile_id), int(user_id))
            if p:
                prefix_parts.append(str(p.get("nipt") or p.get("company_name") or profile_id))
        except Exception:
            prefix_parts.append(str(profile_id))
    prefix_parts.append(direction.lower())
    safe_prefix = "_".join("".join(c for c in x if c.isalnum() or c in ("-", "_"))[:40] for x in prefix_parts if x)

    exports: dict[str, str] = {}
    frames: dict[str, pd.DataFrame] = {}

    def write_table(rows: list[dict], kind: str, preferred: list[str]) -> None:
        if not rows:
            return
        csv_path = EXPORT_DIR / f"{safe_prefix}_{kind}_{ts}.csv"
        xlsx_path = EXPORT_DIR / f"{safe_prefix}_{kind}_{ts}.xlsx"
        # Keep preferred QuickBooks fields first; source fields stay after for control/reconciliation.
        cols = preferred + [c for r in rows for c in r.keys() if c not in preferred]
        cols = list(dict.fromkeys(cols))
        with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader(); w.writerows(rows)
        df = pd.DataFrame(rows).reindex(columns=cols)
        df.to_excel(xlsx_path, index=False)
        exports[f"quickbooks_{kind}_csv"] = str(csv_path)
        exports[f"quickbooks_{kind}_xlsx"] = str(xlsx_path)
        frames[kind] = df

    write_table(
        sales_rows,
        "invoices",
        ["Invoice number", "Customer", "Invoice date", "Due date", "Product/Service", "Item description", "Item quantity", "Item rate", "Item amount", "Item tax code"],
    )
    write_table(
        bill_rows,
        "bills",
        ["Bill no.", "Supplier", "Bill Date", "Due Date", "Account", "Line Description", "Line Amount", "Line Tax Code"],
    )

    if frames:
        complete = EXPORT_DIR / f"{safe_prefix}_complete_{ts}.xlsx"
        with pd.ExcelWriter(complete, engine="openpyxl") as writer:
            for name, df in frames.items():
                sheet = "QB_Invoices" if name == "invoices" else "QB_Bills"
                df.to_excel(writer, sheet_name=sheet, index=False)
            try:
                from openpyxl.styles import Font, PatternFill, Alignment
                from openpyxl.utils import get_column_letter
                for ws in writer.book.worksheets:
                    ws.freeze_panes = "A2"
                    ws.auto_filter.ref = ws.dimensions
                    fill = PatternFill("solid", fgColor="0B3D2E")
                    font = Font(color="FFFFFF", bold=True)
                    for cell in ws[1]:
                        cell.fill = fill; cell.font = font; cell.alignment = Alignment(horizontal="center")
                    for col in range(1, ws.max_column + 1):
                        header = str(ws.cell(1, col).value or "")
                        letter = get_column_letter(col)
                        ws.column_dimensions[letter].width = min(max(12, len(header) + 4), 46)
                        if any(x in header.lower() for x in ["amount", "rate", "quantity", "exchange"]):
                            for row in range(2, ws.max_row + 1):
                                ws.cell(row, col).number_format = '#,##0.00'
            except Exception:
                pass
        exports["quickbooks_complete_xlsx"] = str(complete)

    # ZIP for ALL/easier download
    if len(exports) > 1:
        zip_path = EXPORT_DIR / f"{safe_prefix}_package_{ts}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for path in exports.values():
                if path and Path(path).exists():
                    z.write(path, arcname=Path(path).name)
        exports["quickbooks_package_zip"] = str(zip_path)

    return {
        "ok": True,
        "direction": direction,
        "rows_source": len(rows),
        "invoice_rows": len(sales_rows),
        "bill_rows": len(bill_rows),
        "skipped_negative": skipped_negative,
        "exports": exports,
        "message": "U krijuan CSV/XLSX për QuickBooks. Faturat korrigjuese/negative nuk futen në importin native të QuickBooks; mbeten në raportet tona normale.",
    }


@app.get("/api/quickbooks/export")
def api_quickbooks_export(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    profile_id: int = 0,
    direction: str = "ALL",
    date_from: str = "",
    date_to: str = "",
    account: str = "Purchases",
    product_service: str = "Services",
) -> dict:
    user = current_user(request, authorization)
    if profile_id and not db.get_profile(profile_id, int(user["id"])):
        raise HTTPException(status_code=404, detail="Profili nuk u gjet ose nuk i përket këtij user-i.")
    result = _quickbooks_export_files(
        user_id=int(user["id"]),
        profile_id=profile_id or None,
        direction=direction,
        date_from=date_from,
        date_to=date_to,
        default_account=account or "Purchases",
        default_product_service=product_service or "Services",
    )
    if not result.get("exports"):
        raise HTTPException(status_code=404, detail="Nuk u gjetën fatura për eksport QuickBooks në këtë filtër.")
    return result

@app.get("/api/dashboard")
def api_dashboard(request: Request, authorization: Optional[str] = Header(default=None), profile_id: int = 0) -> dict:
    user = current_user(request, authorization)
    return {"ok": True, **db.dashboard_summary(int(user["id"]), profile_id or None)}


@app.get("/api/invoices")
def api_invoices(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    profile_id: int = 0,
    direction: str = "",
    q: str = "",
    limit: int = 200,
    offset: int = 0,
) -> dict:
    user = current_user(request, authorization)
    rows = db.list_invoices(int(user["id"]), profile_id or None, direction=direction, q=q, limit=limit, offset=offset)
    return {"ok": True, "rows": rows, "count": len(rows)}


@app.get("/api/invoices/{invoice_id}")
def api_invoice_detail(invoice_id: int, request: Request, authorization: Optional[str] = Header(default=None)) -> dict:
    user = current_user(request, authorization)
    inv = db.get_invoice(invoice_id, int(user["id"]))
    if not inv:
        raise HTTPException(status_code=404, detail="Fatura nuk u gjet")
    return {"ok": True, "invoice": inv}


@app.get("/api/invoices/{invoice_id}/print", response_class=HTMLResponse)
def api_invoice_print(invoice_id: int, request: Request, authorization: Optional[str] = Header(default=None)) -> str:
    user = current_user(request, authorization)
    inv = db.get_invoice(invoice_id, int(user["id"]))
    if not inv:
        raise HTTPException(status_code=404, detail="Fatura nuk u gjet")
    return _invoice_print_html(inv)


@app.get("/api/imports")
def api_imports(request: Request, authorization: Optional[str] = Header(default=None), profile_id: int = 0, limit: int = 30) -> dict:
    user = current_user(request, authorization)
    return {"ok": True, "rows": db.list_import_batches(int(user["id"]), profile_id or None, limit=limit)}


@app.get("/api/export")
def api_export(path: str, request: Request, authorization: Optional[str] = Header(default=None)):
    current_user(request, authorization)
    p = Path(path)
    try:
        p = p.resolve()
        allowed = EXPORT_DIR.resolve()
        if allowed not in p.parents and p != allowed:
            raise ValueError("Path jashte exports")
    except Exception:
        raise HTTPException(status_code=400, detail="Path i pavlefshem")
    if not p.exists():
        raise HTTPException(status_code=404, detail="File nuk u gjet")
    return FileResponse(str(p), filename=p.name)
