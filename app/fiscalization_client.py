from __future__ import annotations

import csv
import datetime as dt
import os
import tempfile
import time
import uuid
import zipfile
import io
from zoneinfo import ZoneInfo
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree
from signxml import XMLSigner, XMLVerifier, methods

from .security import decrypt_bytes

BASE_DIR = Path(__file__).resolve().parents[1]
_DEFAULT_EXPORT_DIR = BASE_DIR / "exports"
EXPORT_DIR = Path(os.getenv("EXPORT_DIR", str(Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))) / "exports"))).resolve()

# Timeout-et e API-se se Tatimeve.
# Periudha kryesore zakonisht kthehet shpejt; detajet me FIC jane me te ngadalta
# sepse programi ben nje kerkese te dyte per cdo fature. Keto mund te ndryshohen
# edhe nga .env / environment variables pa prekur kodin.
SOAP_CONNECT_TIMEOUT = int(os.getenv("SOAP_CONNECT_TIMEOUT", "30"))
SOAP_READ_TIMEOUT = int(os.getenv("SOAP_READ_TIMEOUT", "300"))
SOAP_DETAIL_READ_TIMEOUT = int(os.getenv("SOAP_DETAIL_READ_TIMEOUT", "420"))
SOAP_MAIN_RETRIES = int(os.getenv("SOAP_MAIN_RETRIES", "2"))
SOAP_DETAIL_RETRIES = int(os.getenv("SOAP_DETAIL_RETRIES", "2"))
SOAP_RETRY_SLEEP = float(os.getenv("SOAP_RETRY_SLEEP", "2"))
SOAP_MAX_PAGES = int(os.getenv("SOAP_MAX_PAGES", "2000"))

SOAP_ENV = "http://schemas.xmlsoap.org/soap/envelope/"
DSIG = "http://www.w3.org/2000/09/xmldsig#"
FDS_SCHEMA = "https://eFiskalizimi.tatime.gov.al/FiscalizationDataService/schema"

DEFAULT_TEST_WSDL = "https://efiskalizimi-test.tatime.gov.al/FiscalizationDataService-v1/FiscalizationDataService.wsdl"
DEFAULT_PROD_WSDL = "https://efiskalizimi.tatime.gov.al/FiscalizationDataService-v1/FiscalizationDataService.wsdl"
DEFAULT_TEST_SERVICE = "https://efiskalizimi-test.tatime.gov.al/FiscalizationDataService-v1"
DEFAULT_PROD_SERVICE = "https://efiskalizimi.tatime.gov.al/FiscalizationDataService-v1"


@dataclass
class CertificateInfo:
    subject: str
    issuer: str
    serial_number: str
    not_valid_before: str
    not_valid_after: str


@dataclass
class CertificateBundle:
    private_key_pem: bytes
    certificate_pem: bytes
    info: CertificateInfo


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def load_certificate_from_encrypted_file(encrypted_cert_path: str | Path, password: str) -> CertificateBundle:
    encrypted = Path(encrypted_cert_path).read_bytes()
    pfx_bytes = decrypt_bytes(encrypted)
    try:
        private_key, cert, _additional = pkcs12.load_key_and_certificates(
            pfx_bytes, password.encode("utf-8") if password else None
        )
    except Exception as exc:
        raise ValueError("Certifikata nuk u hap. Kontrollo password-in ose file-in .p12/.pfx.") from exc

    if private_key is None or cert is None:
        raise ValueError("Certifikata nuk ka private key ose certifikate te vlefshme.")

    private_key_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    certificate_pem = cert.public_bytes(serialization.Encoding.PEM)

    try:
        not_before = cert.not_valid_before_utc.isoformat()
        not_after = cert.not_valid_after_utc.isoformat()
    except AttributeError:
        not_before = cert.not_valid_before.isoformat()
        not_after = cert.not_valid_after.isoformat()

    subject = cert.subject.rfc4514_string()
    issuer = cert.issuer.rfc4514_string()
    info = CertificateInfo(
        subject=subject,
        issuer=issuer,
        serial_number=str(cert.serial_number),
        not_valid_before=not_before,
        not_valid_after=not_after,
    )
    return CertificateBundle(private_key_pem=private_key_pem, certificate_pem=certificate_pem, info=info)


def test_certificate(encrypted_cert_path: str | Path, password: str) -> dict[str, Any]:
    bundle = load_certificate_from_encrypted_file(encrypted_cert_path, password)
    return {
        "ok": True,
        "subject": bundle.info.subject,
        "issuer": bundle.info.issuer,
        "serial_number": bundle.info.serial_number,
        "valid_from": bundle.info.not_valid_before,
        "valid_to": bundle.info.not_valid_after,
    }


def _albania_tz() -> ZoneInfo:
    return ZoneInfo("Europe/Tirane")


def _iso_now_albania() -> str:
    return dt.datetime.now(_albania_tz()).replace(microsecond=0).isoformat()


def _normalize_request_datetime(value: str, *, end_of_day: bool = False) -> str:
    """Fiscalization Data Service expects ISO datetime with timezone.

    The UI sends YYYY-MM-DD. DPT examples use values like
    2022-01-20T00:00:00+01:00 and 2022-02-19T23:59:59+01:00.
    """
    value = (value or "").strip()
    if not value:
        raise ValueError("Data eshte bosh")
    if "T" in value and (value.endswith("Z") or "+" in value[10:] or "-" in value[10:]):
        return value
    if "T" in value:
        parsed = dt.datetime.fromisoformat(value)
    else:
        d = dt.date.fromisoformat(value)
        t = dt.time(23, 59, 59) if end_of_day else dt.time(0, 0, 0)
        parsed = dt.datetime.combine(d, t)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_albania_tz())
    return parsed.replace(microsecond=0).isoformat()


def _normalize_invoice_direction(direction: str) -> str:
    value = (direction or "SALES").strip().upper()
    if value not in {"SALES", "PURCHASES"}:
        raise ValueError("InvTransactionType duhet te jete SALES ose PURCHASES")
    return value


def build_get_invoices_xml(
    *,
    nipt: str,
    date_from: str = "",
    date_to: str = "",
    direction: str,
    operator_code: str = "",
    business_unit_code: str = "",
    software_code: str = "",
    page: int = 1,
    page_size: int = 100,
    fic: str = "",
) -> etree._Element:
    """Build GetInvoicesRequest according to Fiscalization Data Service XSD.

    Two modes are used:
    1) Period mode: FromDate/ToDate/Page => returns invoice headers.
    2) FIC mode: FIC => returns the full invoice, including Items/I lines.

    DPT live validation requires:
    - root ns3:GetInvoicesRequest with Id="Request" and Version="3"
    - child ns3:InvoicesRequestBody
    - Signature after InvoicesRequestBody
    """
    del nipt, operator_code, business_unit_code, software_code, page_size  # taxpayer is identified by certificate in this service.

    req_uuid = str(uuid.uuid4())
    nsmap = {"ns3": FDS_SCHEMA}
    request = etree.Element(etree.QName(FDS_SCHEMA, "GetInvoicesRequest"), nsmap=nsmap)
    request.set("Id", "Request")
    request.set("Version", "3")

    header = etree.SubElement(request, etree.QName(FDS_SCHEMA, "Header"))
    header.set("SendDateTime", _iso_now_albania())
    header.set("UUID", req_uuid)

    body = etree.SubElement(request, etree.QName(FDS_SCHEMA, "InvoicesRequestBody"))
    body.set("InvTransactionType", _normalize_invoice_direction(direction))
    fic = (fic or "").strip()
    if fic:
        body.set("FIC", fic)
    else:
        body.set("FromDate", _normalize_request_datetime(date_from, end_of_day=False))
        body.set("ToDate", _normalize_request_datetime(date_to, end_of_day=True))
        body.set("Page", str(page))

    return request

def sign_request_element(request_element: etree._Element, bundle: CertificateBundle) -> etree._Element:
    signer = XMLSigner(
        method=methods.enveloped,
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
        c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#",
    )
    # DPT examples use <Signature xmlns="http://www.w3.org/2000/09/xmldsig#">
    # instead of a ds:Signature prefix. Prefixes should be equivalent by XML
    # rules, but older validators sometimes compare more strictly.
    signer.namespaces = {None: DSIG}
    return signer.sign(
        request_element,
        key=bundle.private_key_pem,
        cert=bundle.certificate_pem,
        reference_uri="#Request",
        id_attribute="Id",
        always_add_key_value=False,
    )


def verify_signed_request_locally(signed_request: etree._Element, bundle: CertificateBundle) -> None:
    """Verify before sending to DPT.

    DPT verifies the XML after it parses the bytes we send. Pretty-printing a
    signed XML adds whitespace text nodes and breaks the digest. This local
    verifier helps catch that class of errors before POST.
    """
    # signxml 4.x expects expect_config to be a SignatureConfiguration dataclass.
    # Passing None triggers: "replace() should be called on dataclass instances".
    # Omit expect_config entirely and keep only the certificate + Id attribute.
    XMLVerifier().verify(
        signed_request,
        x509_cert=bundle.certificate_pem,
        id_attribute="Id",
    )


def wrap_soap_envelope(signed_request: etree._Element) -> bytes:
    envelope = etree.Element(etree.QName(SOAP_ENV, "Envelope"), nsmap={"SOAP-ENV": SOAP_ENV})
    etree.SubElement(envelope, etree.QName(SOAP_ENV, "Header"))
    body = etree.SubElement(envelope, etree.QName(SOAP_ENV, "Body"))
    body.append(signed_request)
    # IMPORTANT: never pretty_print signed XML. Added indentation/newlines become
    # text nodes when DPT parses the request and will invalidate DigestValue.
    return etree.tostring(envelope, xml_declaration=True, encoding="utf-8", pretty_print=False)


def verify_signed_soap_bytes_locally(soap_xml: bytes, bundle: CertificateBundle) -> None:
    """Verify the exact bytes that will be posted to DPT.

    Earlier versions verified the request element before it was inserted into the
    SOAP envelope.  This checks the final serialized/re-parsed XML, so if any
    namespace movement or serialization step breaks the signature, we catch it
    before sending.
    """
    parser = etree.XMLParser(remove_blank_text=False, resolve_entities=False)
    root = etree.fromstring(soap_xml, parser=parser)
    request = root.find(f".//{{{FDS_SCHEMA}}}GetInvoicesRequest")
    if request is None:
        raise ValueError("GetInvoicesRequest nuk u gjet brenda SOAP Envelope.")
    XMLVerifier().verify(
        request,
        x509_cert=bundle.certificate_pem,
        id_attribute="Id",
    )


def save_debug_request(xml_bytes: bytes, prefix: str) -> Path:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    safe_prefix = "".join(c for c in prefix if c.isalnum() or c in ("-", "_"))[:50]
    out = EXPORT_DIR / f"{safe_prefix}_request_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.xml"
    out.write_bytes(xml_bytes)
    return out


def post_soap(
    service_url: str,
    xml_bytes: bytes,
    soap_action: str = "",
    *,
    read_timeout: int | None = None,
    retries: int = 0,
) -> requests.Response:
    """POST SOAP request with generous timeout and retry.

    Tatimet shpesh vonohen sidomos kur merren detajet e artikujve me FIC.
    `timeout=(connect, read)` do te thote: deri ne X sekonda per lidhje dhe Y sekonda
    per te pritur pergjigjen pasi lidhja eshte hapur.
    """
    headers = {
        "Content-Type": "text/xml; charset=utf-8",
        "Accept": "text/xml, application/xml, */*",
    }
    if soap_action:
        headers["SOAPAction"] = soap_action

    last_exc: Exception | None = None
    read_timeout = read_timeout or SOAP_READ_TIMEOUT
    for attempt in range(retries + 1):
        try:
            return requests.post(
                service_url,
                data=xml_bytes,
                headers=headers,
                timeout=(SOAP_CONNECT_TIMEOUT, read_timeout),
            )
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(SOAP_RETRY_SLEEP * (attempt + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc


def flatten_element(el: etree._Element, prefix: str = "") -> dict[str, str]:
    data: dict[str, str] = {}
    name = local_name(el.tag)
    base = f"{prefix}.{name}" if prefix else name

    for key, val in el.attrib.items():
        data[f"{base}@{local_name(key)}"] = val

    text = (el.text or "").strip()
    if text and len(el) == 0:
        data[base] = text

    for child in el:
        if not isinstance(child.tag, str):
            continue
        if local_name(child.tag) == "Signature":
            continue
        child_data = flatten_element(child, base)
        for k, v in child_data.items():
            if k in data:
                i = 2
                new_key = f"{k}_{i}"
                while new_key in data:
                    i += 1
                    new_key = f"{k}_{i}"
                data[new_key] = v
            else:
                data[k] = v
    return data


def _pretty_col_name(key: str) -> str:
    """Translate technical XML column names into stable, readable export names."""
    nk = key
    replacements = {
        "Inv@": "Fatura_",
        "Inv.": "Fatura_",
        "Seller@": "Shitesi_",
        "Seller.": "Shitesi_",
        "Buyer@": "Bleresi_",
        "Buyer.": "Bleresi_",
        "PayMethod@": "Pagesa_",
        "PayMethod.": "Pagesa_",
        "I@": "Artikull_",
        "I.": "Artikull_",
        "Artikull@": "Artikull_",
        "Artikull.": "Artikull_",
        "SameTax@": "Tatimi_",
        "SameTax.": "Tatimi_",
    }
    for old, new in replacements.items():
        nk = nk.replace(old, new)
    nk = nk.replace("__", "_").strip("_")
    return nk


def _strip_prefixes(row: dict[str, str]) -> dict[str, str]:
    """Make exported column names usable in Excel."""
    return {_pretty_col_name(k): v for k, v in row.items()}


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    s = str(value).strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _is_effectively_zero(value: Any) -> bool:
    n = _as_float(value)
    return n is not None and abs(n) < 0.000001


def _blank(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def _first_existing(row: dict[str, Any], keys: list[str]) -> Any:
    for k in keys:
        if k in row and not _blank(row.get(k)):
            return row.get(k)
    return None


def _first_existing_suffix(row: dict[str, Any], suffixes: tuple[str, ...]) -> Any:
    for k, v in row.items():
        if not _blank(v) and any(str(k).endswith(suf) for suf in suffixes):
            return v
    return None


def _compact_key(key: str) -> str:
    """Normalize XML/flattened column names for fuzzy field detection.

    Fiscalization XML can flatten Currency as keys like:
    - Fatura_Currency@Code
    - Inv.Currency@Code
    - Currency.Code
    - CurrencyCode

    Removing separators lets us recognize all of them.
    """
    return ''.join(ch for ch in str(key).lower() if ch.isalnum())


def _first_key_contains(row: dict[str, Any], required: tuple[str, ...], endings: tuple[str, ...] = ()) -> Any:
    """Return first non-blank value whose normalized key contains all tokens.

    This is intentionally conservative: it avoids reading random fields while
    catching XML names that vary by separator/prefix.
    """
    req = tuple(t.lower() for t in required)
    end = tuple(t.lower() for t in endings)
    for k, v in row.items():
        if _blank(v):
            continue
        ck = _compact_key(k)
        if all(t in ck for t in req) and (not end or any(ck.endswith(e) for e in end)):
            return v
    return None




BILLING_PERIOD_NODE_NAMES = {
    "period", "invoiceperiod", "billingperiod", "supplyperiod", "taxperiod",
    "servicedateperiod", "serviceperiod", "supplydateorperiod", "supplydate",
    "dateperiod", "invperiod"
}


def _looks_like_billing_period_node(name: str) -> bool:
    n = _compact_key(name)
    return (
        n in BILLING_PERIOD_NODE_NAMES
        or ("period" in n and "pay" not in n and "deadline" not in n)
        or n in {"supplydate", "supplydateorperiod"}
    )


def _copy_billing_period_children(parent: etree._Element, row: dict[str, str], *, prefix: str = "") -> None:
    """Copy invoice/item billing-period nodes into a flat row.

    Fiscalization/e-invoice XML can express service/billing period with nodes such
    as <Period .../>, <InvoicePeriod .../>, <BillingPeriod .../> or
    <SupplyDateOrPeriod .../>. Keep the raw fields, then normalize them to
    Periudha_Faturimit_* columns.
    """
    for child in parent:
        if not isinstance(child.tag, str):
            continue
        lname = local_name(child.tag)
        if not _looks_like_billing_period_node(lname):
            continue
        base = f"{prefix}_{lname}" if prefix else lname
        text = (child.text or "").strip()
        if text:
            row[base] = text
        for k, v in child.attrib.items():
            row[f"{base}@{local_name(k)}"] = v
        # Some standards use child elements inside the period node, e.g.
        # <StartDate>...</StartDate><EndDate>...</EndDate>.
        for sub in child:
            if isinstance(sub.tag, str):
                sub_name = local_name(sub.tag)
                sub_text = (sub.text or "").strip()
                if sub_text:
                    row[f"{base}_{sub_name}"] = sub_text
                for k, v in sub.attrib.items():
                    row[f"{base}_{sub_name}@{local_name(k)}"] = v


def _first_period_value(row: dict[str, Any], *, kind: str) -> Any:
    if kind == "start":
        explicit = [
            "Periudha_Faturimit_Nga", "Fatura_Period@Start", "Fatura_Period@StartDate",
            "Fatura_Period@From", "Fatura_Period@FromDate", "Fatura_Period_StartDate",
            "Fatura_InvoicePeriod@Start", "Fatura_InvoicePeriod@StartDate", "Fatura_InvoicePeriod_StartDate",
            "Fatura_BillingPeriod@Start", "Fatura_BillingPeriod@StartDate", "Fatura_BillingPeriod_StartDate",
            "Fatura_SupplyPeriod@Start", "Fatura_SupplyPeriod@StartDate", "Fatura_SupplyPeriod_StartDate",
            "Fatura_ServicePeriod@Start", "Fatura_ServicePeriod@StartDate", "Fatura_ServicePeriod_StartDate",
            "Fatura_SupplyDateOrPeriod@Start", "Fatura_SupplyDateOrPeriod@StartDate", "Fatura_SupplyDateOrPeriod_StartDate",
            "Fatura_PeriodFrom", "Fatura_StartPeriod", "Fatura_ServiceStartDate", "Fatura_ServiceFromDate",
            "Fatura_ServicePeriodFrom", "Fatura_SupplyStartDate", "Fatura_SupplyFromDate", "Fatura_SupplyPeriodFrom",
            "Fatura_BillingStartDate", "Fatura_BillingFromDate", "Fatura_InvoicePeriodFrom", "Fatura_InvoicePeriodStart",
            "Artikull_Period@Start", "Artikull_Period@StartDate", "Artikull_SupplyDateOrPeriod@Start", "Artikull_SupplyDateOrPeriod@StartDate",
            "Artikull_ServiceStartDate", "Artikull_ServiceFromDate", "Artikull_BillingStartDate", "Artikull_BillingFromDate",
        ]
        val = _first_existing(row, explicit)
        if val is not None:
            return val
        return (_first_key_contains(row, ("period", "start"))
                or _first_key_contains(row, ("period", "from"))
                or _first_key_contains(row, ("supply", "start"))
                or _first_key_contains(row, ("service", "start")))
    if kind == "end":
        explicit = [
            "Periudha_Faturimit_Deri", "Fatura_Period@End", "Fatura_Period@EndDate",
            "Fatura_Period@To", "Fatura_Period@ToDate", "Fatura_Period_EndDate",
            "Fatura_InvoicePeriod@End", "Fatura_InvoicePeriod@EndDate", "Fatura_InvoicePeriod_EndDate",
            "Fatura_BillingPeriod@End", "Fatura_BillingPeriod@EndDate", "Fatura_BillingPeriod_EndDate",
            "Fatura_SupplyPeriod@End", "Fatura_SupplyPeriod@EndDate", "Fatura_SupplyPeriod_EndDate",
            "Fatura_ServicePeriod@End", "Fatura_ServicePeriod@EndDate", "Fatura_ServicePeriod_EndDate",
            "Fatura_SupplyDateOrPeriod@End", "Fatura_SupplyDateOrPeriod@EndDate", "Fatura_SupplyDateOrPeriod_EndDate",
            "Fatura_PeriodTo", "Fatura_EndPeriod", "Fatura_ServiceEndDate", "Fatura_ServiceToDate",
            "Fatura_ServicePeriodTo", "Fatura_SupplyEndDate", "Fatura_SupplyToDate", "Fatura_SupplyPeriodTo",
            "Fatura_BillingEndDate", "Fatura_BillingToDate", "Fatura_InvoicePeriodTo", "Fatura_InvoicePeriodEnd",
            "Artikull_Period@End", "Artikull_Period@EndDate", "Artikull_SupplyDateOrPeriod@End", "Artikull_SupplyDateOrPeriod@EndDate",
            "Artikull_ServiceEndDate", "Artikull_ServiceToDate", "Artikull_BillingEndDate", "Artikull_BillingToDate",
        ]
        val = _first_existing(row, explicit)
        if val is not None:
            return val
        return (_first_key_contains(row, ("period", "end"))
                or _first_key_contains(row, ("period", "to"))
                or _first_key_contains(row, ("supply", "end"))
                or _first_key_contains(row, ("service", "end")))
    # text/single period value
    explicit = [
        "Periudha_Faturimit", "Fatura_Period", "Fatura_InvoicePeriod", "Fatura_BillingPeriod",
        "Fatura_SupplyPeriod", "Fatura_ServicePeriod", "Fatura_SupplyDateOrPeriod",
        "Fatura_SupplyDate", "Fatura_PeriodDescription", "Artikull_Period", "Artikull_SupplyDateOrPeriod",
    ]
    val = _first_existing(row, explicit)
    if val is not None:
        return val
    return (_first_key_contains(row, ("period",))
            or _first_key_contains(row, ("supplydate",))
            or _first_key_contains(row, ("serviceperiod",)))


def _normalize_billing_period(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize optional billing/service period to clear Excel columns.

    If the XML has no period node, these columns stay blank and Ka_Periudhe_Faturimi
    is "Jo". If it exists, it is shown like currency: as friendly columns plus raw
    technical fields retained at the end of Excel if needed.
    """
    row = dict(row)
    start = _first_period_value(row, kind="start")
    end = _first_period_value(row, kind="end")
    text = _first_period_value(row, kind="text")

    if not _blank(start):
        row["Periudha_Faturimit_Nga"] = str(start).strip()
    else:
        row.setdefault("Periudha_Faturimit_Nga", "")
    if not _blank(end):
        row["Periudha_Faturimit_Deri"] = str(end).strip()
    else:
        row.setdefault("Periudha_Faturimit_Deri", "")

    if not _blank(start) and not _blank(end):
        row["Periudha_Faturimit"] = f"{str(start).strip()} - {str(end).strip()}"
    elif not _blank(text):
        row["Periudha_Faturimit"] = str(text).strip()
    elif not _blank(start):
        row["Periudha_Faturimit"] = str(start).strip()
    else:
        row.setdefault("Periudha_Faturimit", "")

    row["Ka_Periudhe_Faturimi"] = "Po" if not _blank(row.get("Periudha_Faturimit")) else "Jo"

    # Clear business/accounting naming: this is NOT the search/request period.
    # It is the service/billing period written inside the invoice XML, e.g.
    # invoice issued in March but service period 01/02/2026-28/02/2026.
    row["Periudha_Sherbimit"] = row.get("Periudha_Faturimit", "")
    row["Periudha_Sherbimit_Nga"] = row.get("Periudha_Faturimit_Nga", "")
    row["Periudha_Sherbimit_Deri"] = row.get("Periudha_Faturimit_Deri", "")
    row["Ka_Periudhe_Sherbimi"] = row.get("Ka_Periudhe_Faturimi", "Jo")

    # Useful accounting period/month: based on service period start date, not issue date.
    service_start = str(row.get("Periudha_Sherbimit_Nga") or "").strip()
    service_month = _ym_from_date_string(service_start)
    issue_month = _ym_from_date_string(str(row.get("Data_Fatures") or row.get("Fatura_IssueDateTime") or ""))
    row["Muaji_Sherbimit"] = service_month or ""
    row["Ndryshon_Nga_Data_Fatures"] = "Po" if service_month and issue_month and service_month != issue_month else "Jo"
    return row


def _ym_from_date_string(value: str) -> str:
    """Return YYYY-MM from strings like 2026-02-01 or 2026-02-01T..."""
    if not value:
        return ""
    import re
    m = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", str(value))
    if not m:
        return ""
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"


def _copy_period_attrs_from_invoice(inv: etree._Element, row: dict[str, str], *, prefix: str = "Fatura") -> None:
    """Some e-invoices expose billing/service period as attributes on Inv itself.

    Examples can be ServiceStartDate/ServiceEndDate, SupplyStartDate/SupplyEndDate,
    PeriodFrom/PeriodTo, etc. Copy them to predictable keys so the normalizer can
    pick them up. This is intentionally conservative and ignores PayDeadline.
    """
    for k, v in inv.attrib.items():
        ck = _compact_key(k)
        if "deadline" in ck or "pay" in ck:
            continue
        if any(token in ck for token in ("period", "service", "supply")) and any(token in ck for token in ("start", "from", "end", "to", "date")):
            row[f"{prefix}_{local_name(k)}"] = v

def _normalize_currency(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize currency and exchange-rate fields when Tatime XML returns them.

    According to the fiscalization/e-invoice specs, foreign-currency invoices can
    contain an invoice Currency with Code and ExRate. In flattened XML these often
    appear as keys such as Fatura_Currency@Code and Fatura_Currency@ExRate, not
    only CurrencyCode/ExRate.
    """
    row = dict(row)

    # Direct names first, then fuzzy names from XML nodes/attributes.
    currency = _first_existing(row, [
        "Monedha", "Monedha_XML",
        # direct child parsed from <Inv><Currency Code=... ExRate=.../>
        "Currency@Code", "Currency.Code", "Currency_Code", "Currency",
        "Currency@CurrencyCode", "Currency.CurrencyCode", "Currency_CurrencyCode",
        "Curr@Code", "Curr.Code", "Curr_Code", "Curr",
        # flattened/pretty variants
        "Fatura_Currency@Code", "Fatura_Currency.Code", "Fatura_Currency_Code",
        "Fatura_Currency@CurrencyCode", "Fatura_Currency.CurrencyCode", "Fatura_Currency_CurrencyCode",
        "Fatura_CurrencyCode", "Fatura_CurrCode", "Fatura_Currency", "Fatura_Curr",
        "Inv_Currency@Code", "Inv_Currency.Code", "Inv_Currency_Code",
        "Inv_Currency@CurrencyCode", "Inv_Currency.CurrencyCode", "Inv_Currency_CurrencyCode",
        "Inv_CurrencyCode", "Inv_CurrCode",
        "CurrencyCode", "CurrCode", "Code",
        "Artikull_Currency@Code", "Artikull_CurrencyCode", "Pagesa_Currency@Code", "Pagesa_CurrencyCode",
    ]) or _first_key_contains(row, ("currency", "code"), ("code",)) \
       or _first_key_contains(row, ("curr", "code"), ("code",))

    rate = _first_existing(row, [
        "Kursi", "Kursi_XML",
        # direct child parsed from <Currency ExRate=.../>
        "Currency@ExRate", "Currency.ExRate", "Currency_ExRate",
        "Currency@ExchangeRate", "Currency.ExchangeRate", "Currency_ExchangeRate",
        "Currency@Rate", "Currency.Rate", "Currency_Rate",
        "Curr@ExRate", "Curr.ExRate", "Curr_ExRate",
        "Curr@ExchangeRate", "Curr.ExchangeRate", "Curr_ExchangeRate",
        # flattened/pretty variants
        "Fatura_Currency@ExRate", "Fatura_Currency.ExRate", "Fatura_Currency_ExRate",
        "Fatura_Currency@ExchangeRate", "Fatura_Currency.ExchangeRate", "Fatura_Currency_ExchangeRate",
        "Fatura_Currency@Rate", "Fatura_Currency.Rate", "Fatura_Currency_Rate",
        "Fatura_ExchangeRate", "Fatura_ExRate", "Fatura_CurrRate", "Fatura_CurrencyRate",
        "Inv_Currency@ExRate", "Inv_Currency.ExRate", "Inv_Currency_ExRate",
        "Inv_Currency@ExchangeRate", "Inv_Currency.ExchangeRate", "Inv_Currency_ExchangeRate",
        "Inv_ExchangeRate", "Inv_ExRate", "Inv_CurrRate", "Inv_CurrencyRate",
        "ExRate", "ExchangeRate", "Rate",
        "Pagesa_ExchangeRate", "Pagesa_ExRate", "Pagesa_Currency@ExRate",
    ]) or _first_key_contains(row, ("currency", "exrate"), ("exrate",)) \
       or _first_key_contains(row, ("currency", "exchangerate"), ("exchangerate",)) \
       or _first_key_contains(row, ("currency", "rate"), ("rate",)) \
       or _first_key_contains(row, ("exrate",), ("exrate",))

    if _blank(currency):
        currency = "ALL"
    if _blank(rate):
        rate = "1"

    currency = str(currency).strip().upper()
    rate = str(rate).strip() if rate is not None else "1"
    # Do not let random generic <Code> fields become a currency code. A valid
    # ISO-style currency here should be 3 letters. If the XML had no currency
    # node, keep it as ALL and make the status clear.
    if not (len(currency) == 3 and currency.isalpha()):
        currency = "ALL"
        rate = "1"

    row["Monedha"] = currency
    row["Kursi"] = rate
    row["Monedha_Qarte"] = "ALL / Lek" if currency == "ALL" else f"{currency} @ {rate}"
    row["Ka_Valute"] = "Jo" if currency == "ALL" else "Po"
    row["Shenim_Monedha"] = (
        "Vlerat jane ne leke / ALL" if currency == "ALL"
        else "Fature ne valute; vlerat TotPrice/TaxFreeAmt nga Tatimet jane ne ALL, ndersa kolonat *_ne_Monedhe jane llogaritur me kursin XML"
    )

    # Make foreign-currency invoices clear in Excel. In the Fiscalization Data
    # Service response, amounts such as TotPrice/TaxFreeAmt usually arrive in
    # ALL even when the invoice has <Currency Code="EUR" ExRate="95.58"/>.
    # Therefore we keep the official ALL values and add calculated original
    # currency values by dividing by the XML exchange rate.
    row = _add_currency_amount_columns(row)
    return row


def _fmt_amount(value: float | None) -> str:
    if value is None:
        return ""
    if abs(value - round(value)) < 0.0000001:
        return str(int(round(value)))
    return f"{value:.4f}".rstrip("0").rstrip(".")


def _add_all_and_currency_pair(row: dict[str, Any], source: str, all_col: str, currency_col: str) -> None:
    amount = _as_float(row.get(source))
    if amount is None:
        return
    row.setdefault(all_col, _fmt_amount(amount))
    currency = str(row.get("Monedha") or "ALL").upper().strip()
    rate = _as_float(row.get("Kursi")) or 1.0
    if currency != "ALL" and rate not in (0, None):
        row[currency_col] = _fmt_amount(amount / rate)
    else:
        row.setdefault(currency_col, "")


def _add_currency_amount_columns(row: dict[str, Any]) -> dict[str, Any]:
    row = dict(row)
    # Summary/header amounts
    _add_all_and_currency_pair(row, "Totali", "Totali_ALL", "Totali_ne_Monedhe")
    _add_all_and_currency_pair(row, "Pa_TVSH", "Pa_TVSH_ALL", "Pa_TVSH_ne_Monedhe")
    _add_all_and_currency_pair(row, "Fatura_TotPrice", "Totali_ALL", "Totali_ne_Monedhe")
    _add_all_and_currency_pair(row, "Fatura_TaxFreeAmt", "Pa_TVSH_ALL", "Pa_TVSH_ne_Monedhe")

    # Item amounts
    _add_all_and_currency_pair(row, "Cmimi_pa_TVSH", "Cmimi_pa_TVSH_ALL", "Cmimi_pa_TVSH_ne_Monedhe")
    _add_all_and_currency_pair(row, "Cmimi_me_TVSH", "Cmimi_me_TVSH_ALL", "Cmimi_me_TVSH_ne_Monedhe")
    _add_all_and_currency_pair(row, "Vlera_pa_TVSH", "Vlera_pa_TVSH_ALL", "Vlera_pa_TVSH_ne_Monedhe")
    _add_all_and_currency_pair(row, "TVSH", "TVSH_ALL", "TVSH_ne_Monedhe")
    _add_all_and_currency_pair(row, "Vlera_me_TVSH", "Vlera_me_TVSH_ALL", "Vlera_me_TVSH_ne_Monedhe")
    return row


def _set_common_amount(row: dict[str, Any], dst: str, value: Any) -> None:
    # Do not overwrite a good value, but fill blanks and technical zero placeholders.
    if value is None or _blank(value):
        return
    current = row.get(dst)
    if _blank(current):
        row[dst] = value
        return
    cur_n = _as_float(current)
    new_n = _as_float(value)
    if cur_n is not None and new_n is not None and abs(cur_n) < 0.000001 and abs(new_n) > 0.000001:
        row[dst] = value


def _unify_vat_purchase_values(row: dict[str, Any]) -> dict[str, Any]:
    """Put TAX_FREE, 0% and 20% purchase values into the same accounting columns.

    Tatime XML can return VAT-free, zero-rated and standard VAT rows with
    different attribute names. The accountant should not have to search across
    many technical columns. This function normalizes all variants to:
    Vlera_pa_TVSH, Norma_TVSH, TVSH, Vlera_me_TVSH.
    """
    row = dict(row)

    net = _first_existing(row, [
        "Vlera_pa_TVSH", "Artikull_PB", "Artikull_PriceBefVAT", "Artikull_PriceBeforeVAT",
        "Artikull_Amt", "Artikull_Amount", "Artikull_NetAmount", "Artikull_TaxFreeAmt",
        "Artikull_ExemptFromVAT", "Fatura_TaxFreeAmt",
        "Tatimi_PriceBefVAT", "Tatimi_Amt", "Tatimi_Amount", "SameTax_PriceBefVAT",
    ]) or _first_existing_suffix(row, ("PriceBefVAT", "PriceBeforeVAT", "TaxFreeAmt", "ExemptFromVAT", "NetAmount"))

    vat = _first_existing(row, [
        "TVSH", "Artikull_VA", "Artikull_VATAmt", "Artikull_TaxAmt", "Artikull_VATAmount",
        "Tatimi_VATAmt", "Tatimi_TaxAmt", "SameTax_VATAmt",
    ]) or _first_existing_suffix(row, ("VATAmt", "VATAmount", "TaxAmt"))

    gross = _first_existing(row, [
        "Vlera_me_TVSH", "Artikull_PA", "Artikull_TotPrice", "Artikull_GrossAmount",
        "Artikull_AmountAfterVAT", "Fatura_TotPrice",
    ]) or _first_existing_suffix(row, ("TotPrice", "GrossAmount", "AmountAfterVAT", "PriceAfterVAT"))

    rate = _first_existing(row, [
        "Norma_TVSH", "Artikull_VR", "Artikull_VATRate", "Tatimi_VATRate", "SameTax_VATRate",
    ]) or _first_existing_suffix(row, ("VATRate",))

    # If only net and VAT exist, compute gross. If VAT is missing for TAX_FREE/0%, force it to 0.
    net_n = _as_float(net)
    vat_n = _as_float(vat)
    gross_n = _as_float(gross)
    rate_n = _as_float(rate)
    ex = str(row.get("Perjashtimi_TVSH") or row.get("Artikull_EX") or "").strip()

    if vat is None and (ex or (rate_n is not None and abs(rate_n) < 0.000001)):
        vat = "0"
        vat_n = 0.0
    if gross is None and net_n is not None and vat_n is not None:
        gross = str(net_n + vat_n)
    if net is None and gross_n is not None and vat_n is not None:
        net = str(gross_n - vat_n)
    if rate is None and vat_n is not None and abs(vat_n) < 0.000001 and (net_n or gross_n):
        rate = "0"

    _set_common_amount(row, "Vlera_pa_TVSH", net)
    _set_common_amount(row, "TVSH", vat)
    _set_common_amount(row, "Norma_TVSH", rate)
    _set_common_amount(row, "Vlera_me_TVSH", gross)

    # Keep technical treatment only as an explanation column, never as a separate amount column.
    row["Tipi_TVSH"] = _vat_label(row)
    return row


def _item_has_real_value(row: dict[str, str]) -> bool:
    """Filter empty fiscalization item artifacts.

    Some purchase detail responses include item-like rows with only zeros and a VAT
    rate. Those rows make Excel look disordered and are not useful accounting
    lines. Keep negative values, TAX_FREE rows with an amount, and rows that have
    a real quantity/name/code plus a non-zero amount.
    """
    money_keys = [
        "Vlera_pa_TVSH", "TVSH", "Vlera_me_TVSH",
        "Artikull_UPB", "Artikull_UPA", "Artikull_PB", "Artikull_PA",
        "Artikull_VA", "Artikull_Price", "Artikull_TotPrice", "Artikull_TaxAmt",
        "Artikull_Amount", "Artikull_DiscountAmt", "Artikull_ExemptFromVAT",
        "Artikull_PriceBefVAT", "Artikull_TaxFreeAmt", "Tatimi_PriceBefVAT",
    ]
    qty_keys = ["Artikull_Q", "Artikull_Qty", "Artikull_Quantity"]
    any_money = False
    for k in money_keys:
        if k in row:
            n = _as_float(row.get(k))
            if n is not None and abs(n) > 0.000001:
                any_money = True
                break
    if any_money:
        return True

    # If there is no money, keep only if quantity is non-zero AND a visible item
    # identifier exists. This avoids empty rows like 0/0/20/0/0.
    any_qty = any((_as_float(row.get(k)) or 0) != 0 for k in qty_keys if k in row)
    has_identity = any(str(row.get(k, "")).strip() for k in [
        "Artikull_N", "Artikull_Name", "Artikull_C", "Artikull_Code", "Artikull_U", "Artikull_Unit",
    ])
    return bool(any_qty and has_identity)


def _normalize_item_row(row: dict[str, str], direction: str = "") -> dict[str, str]:
    row = dict(row)
    if direction:
        row.setdefault("Drejtimi", "Blerje" if direction.upper() == "PURCHASES" else "Shitje")
    # Friendly duplicate names for the most-used fiscalization attributes.
    aliases = {
        "Fatura_IssueDateTime": "Data_Fatures",
        "Fatura_InvOrdNum": "Nr_Fatures",
        "Fatura_FIC": "FIC",
        "Fatura_IIC": "IIC",
        "Shitesi_IDNum": "Shitesi_NIPT",
        "Shitesi_Name": "Shitesi_Emri",
        "Bleresi_IDNum": "Bleresi_NIPT",
        "Bleresi_Name": "Bleresi_Emri",
        "Artikull_N": "Artikulli",
        "Artikull_Name": "Artikulli",
        "Artikull_C": "Kodi_Artikullit",
        "Artikull_Code": "Kodi_Artikullit",
        "Artikull_U": "Njesia",
        "Artikull_Unit": "Njesia",
        "Artikull_Q": "Sasia",
        "Artikull_Qty": "Sasia",
        "Artikull_UPB": "Cmimi_pa_TVSH",
        "Artikull_UPA": "Cmimi_me_TVSH",
        "Artikull_PB": "Vlera_pa_TVSH",
        "Artikull_VR": "Norma_TVSH",
        "Artikull_VA": "TVSH",
        "Artikull_PA": "Vlera_me_TVSH",
        "Artikull_TotPrice": "Vlera_me_TVSH",
        "Artikull_GrossAmount": "Vlera_me_TVSH",
        "Artikull_PriceBefVAT": "Vlera_pa_TVSH",
        "Artikull_PriceBeforeVAT": "Vlera_pa_TVSH",
        "Artikull_Amount": "Vlera_pa_TVSH",
        "Artikull_TaxFreeAmt": "Vlera_pa_TVSH",
        "Artikull_ExemptFromVAT": "Vlera_pa_TVSH",
        "Artikull_VATAmt": "TVSH",
        "Artikull_TaxAmt": "TVSH",
        "Artikull_VATRate": "Norma_TVSH",
        "Artikull_EX": "Perjashtimi_TVSH",
    }
    for src, dst in aliases.items():
        if src in row and row.get(src) not in (None, ""):
            row.setdefault(dst, row[src])

    # Put TAX_FREE, 0% and 20% in the same value columns.
    row = _unify_vat_purchase_values(row)
    row = _normalize_billing_period(row)
    row = _normalize_currency(row)
    return row


def _normalize_summary_row(row: dict[str, str], direction: str = "") -> dict[str, str]:
    row = dict(row)
    if direction:
        row.setdefault("Drejtimi", "Blerje" if direction.upper() == "PURCHASES" else "Shitje")
    aliases = {
        "Fatura_IssueDateTime": "Data_Fatures",
        "Fatura_InvOrdNum": "Nr_Fatures",
        "Fatura_TypeOfInv": "Lloji_Fatures",
        "Fatura_TotPrice": "Totali",
        "Fatura_TaxFreeAmt": "Pa_TVSH",
        "Fatura_FIC": "FIC",
        "Fatura_IIC": "IIC",
        "Shitesi_IDNum": "Shitesi_NIPT",
        "Shitesi_Name": "Shitesi_Emri",
        "Bleresi_IDNum": "Bleresi_NIPT",
        "Bleresi_Name": "Bleresi_Emri",
    }
    for src, dst in aliases.items():
        if src in row and row.get(src) not in (None, ""):
            row.setdefault(dst, row[src])
    row = _normalize_billing_period(row)
    row = _normalize_currency(row)
    return row


SUMMARY_COLUMN_ORDER = [
    "Drejtimi", "Data_Fatures", "Nr_Fatures", "Lloji_Fatures",
    "Periudha_Sherbimit", "Periudha_Sherbimit_Nga", "Periudha_Sherbimit_Deri", "Ka_Periudhe_Sherbimi", "Muaji_Sherbimit", "Ndryshon_Nga_Data_Fatures",
    "Periudha_Faturimit", "Periudha_Faturimit_Nga", "Periudha_Faturimit_Deri", "Ka_Periudhe_Faturimi",
    "Monedha_Qarte", "Monedha", "Kursi", "Ka_Valute",
    "Totali_ALL", "Totali_ne_Monedhe", "Totali",
    "Pa_TVSH_ALL", "Pa_TVSH_ne_Monedhe", "Pa_TVSH",
    "FIC", "IIC", "Shitesi_NIPT", "Shitesi_Emri", "Bleresi_NIPT", "Bleresi_Emri",
    "Fatura_IsEinvoice", "Fatura_IsReverseCharge", "Fatura_PayDeadline", "Items_Count",
]


def _vat_label(row: dict[str, str]) -> str:
    ex = str(row.get("Perjashtimi_TVSH") or row.get("Artikull_EX") or "").strip()
    rate = _as_float(row.get("Norma_TVSH") or row.get("Artikull_VR"))
    vat = _as_float(row.get("TVSH") or row.get("Artikull_VA"))
    gross = _as_float(row.get("Vlera_me_TVSH") or row.get("Artikull_PA"))
    net = _as_float(row.get("Vlera_pa_TVSH") or row.get("Artikull_PB"))

    if ex:
        return ex
    if rate is not None and abs(rate) > 0.000001:
        return f"TVSH {rate:g}%"
    if vat is not None and abs(vat) > 0.000001:
        return "Me TVSH"
    if (gross is not None and abs(gross) > 0.000001) or (net is not None and abs(net) > 0.000001):
        return "Pa TVSH"
    return ""

ITEM_COLUMN_ORDER = [
    "Drejtimi", "Data_Fatures", "Nr_Fatures", "Artikull_Rreshti",
    "Periudha_Sherbimit", "Periudha_Sherbimit_Nga", "Periudha_Sherbimit_Deri", "Ka_Periudhe_Sherbimi", "Muaji_Sherbimit", "Ndryshon_Nga_Data_Fatures",
    "Periudha_Faturimit", "Periudha_Faturimit_Nga", "Periudha_Faturimit_Deri", "Ka_Periudhe_Faturimi",
    "Shitesi_NIPT", "Shitesi_Emri",
    "Bleresi_NIPT", "Bleresi_Emri", "Artikulli", "Kodi_Artikullit", "Njesia", "Sasia",
    "Cmimi_pa_TVSH", "Cmimi_me_TVSH", "Vlera_pa_TVSH", "Norma_TVSH", "TVSH", "Vlera_me_TVSH",
    "Monedha_Qarte", "Monedha", "Kursi", "Ka_Valute", "Tipi_TVSH", "Perjashtimi_TVSH", "FIC", "IIC",
]


def _sort_key(row: dict[str, str]) -> tuple[int, str, int, str, int]:
    # Preserve invoice order returned by Tatime/FIC details first. This is crucial
    # for purchases: VAT and VAT-free item lines must stay under the same invoice,
    # not be visually split into separate areas.
    seq = _as_float(row.get("Rend_Fature") or row.get("_Rend_Fature"))
    date = str(row.get("Data_Fatures") or row.get("Fatura_IssueDateTime") or "")
    nr = _as_float(row.get("Nr_Fatures") or row.get("Fatura_InvOrdNum"))
    line = _as_float(row.get("Artikull_Rreshti") or row.get("_Rend_Artikull"))
    return (int(seq or 0), date, int(nr or 0), str(row.get("FIC") or row.get("Fatura_FIC") or ""), int(line or 0))


def _ordered_columns(rows: list[dict[str, str]], preferred: list[str]) -> list[str]:
    keys = []
    seen = set()
    for k in preferred:
        if any(k in row for row in rows):
            keys.append(k); seen.add(k)
    for row in rows:
        for k in row.keys():
            if k not in seen:
                keys.append(k); seen.add(k)
    return keys if keys else ["Info"]

def _direct_children(el: etree._Element, child_name: str) -> list[etree._Element]:
    return [c for c in el if isinstance(c.tag, str) and local_name(c.tag) == child_name]


def _find_invoice_nodes(root: etree._Element) -> list[etree._Element]:
    invoices: list[etree._Element] = []
    for el in root.iter():
        if isinstance(el.tag, str) and local_name(el.tag) == "Inv":
            invoices.append(el)
    return invoices


def _response_invoice_count(root: etree._Element) -> int | None:
    for el in root.iter():
        if isinstance(el.tag, str) and local_name(el.tag) == "Invoices":
            if "count" in el.attrib:
                try:
                    return int(el.attrib.get("count") or 0)
                except ValueError:
                    return None
    return None


def _invoice_base_row(inv: etree._Element, direction: str = "") -> dict[str, str]:
    row: dict[str, str] = {f"Inv@{local_name(k)}": v for k, v in inv.attrib.items()}
    if direction:
        row["Direction"] = direction

    for child_name in ("Seller", "Buyer"):
        children = _direct_children(inv, child_name)
        if children:
            child = children[0]
            for k, v in child.attrib.items():
                row[f"{child_name}@{local_name(k)}"] = v

    # Foreign-currency invoices normally expose currency as a DIRECT child of Inv,
    # e.g. <Currency Code="EUR" ExRate="98.15"/>. Earlier versions ignored
    # this node, so EUR/USD invoices fell back to ALL/1 even when the XML had
    # the correct currency. Keep these fields in the base row so every item line
    # inherited from this invoice also has Monedha/Kursi.
    for child_name in ("Currency", "Curr", "ExchangeRate"):
        children = _direct_children(inv, child_name)
        if children:
            child = children[0]
            if child.text and child.text.strip():
                row[f"{child_name}"] = child.text.strip()
            for k, v in child.attrib.items():
                row[f"{child_name}@{local_name(k)}"] = v

    # Optional invoice/service billing period, when present in e-invoice XML.
    # This is the real service/billing period of the invoice, not the search period.
    _copy_period_attrs_from_invoice(inv, row, prefix="Fatura")
    _copy_billing_period_children(inv, row, prefix="Fatura")

    pay_methods = _direct_children(inv, "PayMethods")
    if pay_methods:
        methods = _direct_children(pay_methods[0], "PayMethod")
        if methods:
            # Keep first payment method in summary; all details remain in raw XML.
            for k, v in methods[0].attrib.items():
                row[f"PayMethod@{local_name(k)}"] = v
            row["PayMethods_Count"] = str(len(methods))

    same_taxes = _direct_children(inv, "SameTaxes")
    if same_taxes:
        taxes = _direct_children(same_taxes[0], "SameTax")
        row["SameTaxes_Count"] = str(len(taxes))

    items = []
    for items_node in _direct_children(inv, "Items"):
        items.extend(_direct_children(items_node, "I"))
    row["Items_Count"] = str(len(items))
    return _strip_prefixes(row)


def parse_invoice_response(xml_bytes: bytes, *, direction: str = "") -> dict[str, Any]:
    """Parse DPT response into invoice summary rows and item rows.

    Important: a period request usually returns only invoice headers. Full item
    lines are normally available from a second request by FIC.
    """
    # Some users save XML from the browser and the file starts with:
    # "This XML file does not appear...". Strip anything before the first tag.
    if not xml_bytes.lstrip().startswith(b"<"):
        idx = xml_bytes.find(b"<")
        if idx >= 0:
            xml_bytes = xml_bytes[idx:]
    root = etree.fromstring(xml_bytes)
    reported_count = _response_invoice_count(root)
    invoices = _find_invoice_nodes(root)

    if reported_count == 0 or not invoices:
        return {
            "reported_count": reported_count or 0,
            "invoice_rows": [],
            "item_rows": [],
            "fics": [],
            "has_items": False,
        }

    invoice_rows: list[dict[str, str]] = []
    item_rows: list[dict[str, str]] = []
    fics: list[str] = []

    for inv_idx, inv in enumerate(invoices, start=1):
        base = _normalize_summary_row(_invoice_base_row(inv, direction=direction), direction=direction)
        base["Rend_Fature"] = str(inv_idx)
        invoice_rows.append(base)
        fic = inv.attrib.get("FIC", "").strip()
        if fic:
            fics.append(fic)

        found_items: list[etree._Element] = []
        for items_node in _direct_children(inv, "Items"):
            found_items.extend(_direct_children(items_node, "I"))

        for idx, item in enumerate(found_items, start=1):
            row = dict(base)
            row["Rend_Fature"] = base.get("Rend_Fature", "")
            row["Artikull_Rreshti"] = str(idx)
            for k, v in item.attrib.items():
                row[f"Artikull@{local_name(k)}"] = v
            _copy_billing_period_children(item, row, prefix="Artikull")
            row = _normalize_item_row(_strip_prefixes(row), direction=direction)
            if _item_has_real_value(row):
                item_rows.append(row)

    # de-duplicate while preserving order
    fics = list(dict.fromkeys(fics))
    return {
        "reported_count": reported_count if reported_count is not None else len(invoice_rows),
        "invoice_rows": invoice_rows,
        "item_rows": item_rows,
        "fics": fics,
        "has_items": bool(item_rows),
    }


def _safe_excel_sheet_name(name: str) -> str:
    bad = '[]:*?/\\'
    for c in bad:
        name = name.replace(c, "_")
    return (name or "Sheet")[:31]


def _write_csv(rows: list[dict[str, str]], path: Path, *, preferred_columns: list[str] | None = None) -> None:
    all_keys = _ordered_columns(rows, preferred_columns or []) if rows else ["Info"]
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=all_keys, extrasaction="ignore")
        writer.writeheader()
        if rows:
            writer.writerows(rows)


def export_rows(rows: list[dict[str, str]], prefix: str) -> dict[str, str]:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_prefix = "".join(c for c in prefix if c.isalnum() or c in ("-", "_"))[:70]
    csv_path = EXPORT_DIR / f"{safe_prefix}_{timestamp}.csv"
    xlsx_path = EXPORT_DIR / f"{safe_prefix}_{timestamp}.xlsx"

    _write_csv(rows, csv_path)
    df = pd.DataFrame(rows if rows else [{"Info": "Nuk u gjeten rreshta."}])
    if rows:
        df = df.reindex(columns=_ordered_columns(rows, []))
    df.to_excel(xlsx_path, index=False)
    return {"csv": str(csv_path), "xlsx": str(xlsx_path)}


def _clean_summary_rows(rows: list[dict[str, str]], direction_hint: str = "") -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for r in rows:
        row = _normalize_summary_row(_strip_prefixes(dict(r)), direction=direction_hint)
        cleaned.append(row)
    return cleaned


def _clean_item_rows(rows: list[dict[str, str]], direction_hint: str = "") -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for r in rows:
        row = _normalize_item_row(_strip_prefixes(dict(r)), direction=direction_hint)
        if _item_has_real_value(row):
            cleaned.append(row)
    return cleaned


def _numberify_columns(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    out = df.copy()
    for c in cols:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce")
    return out


def _apply_excel_layout(writer: pd.ExcelWriter, sheet_names: list[str]) -> None:
    """Professional Excel layout without requiring the user to clean columns manually."""
    try:
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except Exception:
        return
    for sheet_name in sheet_names:
        if sheet_name not in writer.book.sheetnames:
            continue
        ws = writer.book[sheet_name]
        if ws.max_row < 1:
            continue
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        header_fill = PatternFill("solid", fgColor="1F4E78")
        header_font = Font(color="FFFFFF", bold=True)
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for col in range(1, ws.max_column + 1):
            letter = get_column_letter(col)
            header = str(ws.cell(1, col).value or "")
            max_len = len(header)
            for row in range(2, min(ws.max_row, 200) + 1):
                value = ws.cell(row, col).value
                if value is not None:
                    max_len = max(max_len, min(len(str(value)), 60))
            ws.column_dimensions[letter].width = max(10, min(max_len + 2, 42))
            if header in {"Vlera_pa_TVSH", "TVSH", "Vlera_me_TVSH", "Cmimi_pa_TVSH", "Cmimi_me_TVSH", "Totali", "Pa_TVSH", "Totali_ALL", "Totali_ne_Monedhe", "Pa_TVSH_ALL", "Pa_TVSH_ne_Monedhe", "Cmimi_pa_TVSH_ALL", "Cmimi_pa_TVSH_ne_Monedhe", "Cmimi_me_TVSH_ALL", "Cmimi_me_TVSH_ne_Monedhe", "Vlera_pa_TVSH_ALL", "Vlera_pa_TVSH_ne_Monedhe", "TVSH_ALL", "TVSH_ne_Monedhe", "Vlera_me_TVSH_ALL", "Vlera_me_TVSH_ne_Monedhe", "Sasia", "Kursi"}:
                for row in range(2, ws.max_row + 1):
                    ws.cell(row, col).number_format = '#,##0.00'


def _accounting_purchase_rows(item_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Create a clean purchase sheet: invoice order first, item order second, VAT status only as information.

    This avoids the confusing situation where VAT and TAX_FREE lines look like two
    unrelated blocks. Every article line stays under its own invoice.
    """
    out: list[dict[str, str]] = []
    for row in sorted(item_rows, key=_sort_key):
        if str(row.get("Drejtimi", "")).lower() not in {"blerje", "purchases", "purchase"}:
            continue
        out.append({
            "Data": row.get("Data_Fatures", ""),
            "Nr_Fature": row.get("Nr_Fatures", ""),
            "Periudha_Sherbimit": row.get("Periudha_Sherbimit", row.get("Periudha_Faturimit", "")),
            "Sherbimi_Nga": row.get("Periudha_Sherbimit_Nga", row.get("Periudha_Faturimit_Nga", "")),
            "Sherbimi_Deri": row.get("Periudha_Sherbimit_Deri", row.get("Periudha_Faturimit_Deri", "")),
            "Muaji_Sherbimit": row.get("Muaji_Sherbimit", ""),
            "Ndryshon_Nga_Data_Fatures": row.get("Ndryshon_Nga_Data_Fatures", "Jo"),
            "Ka_Periudhe_Sherbimi": row.get("Ka_Periudhe_Sherbimi", row.get("Ka_Periudhe_Faturimi", "Jo")),
            "Furnitor_NIPT": row.get("Shitesi_NIPT", ""),
            "Furnitor": row.get("Shitesi_Emri", ""),
            "Bleres_NIPT": row.get("Bleresi_NIPT", ""),
            "Bleres": row.get("Bleresi_Emri", ""),
            "Rreshti": row.get("Artikull_Rreshti", ""),
            "Artikulli": row.get("Artikulli", ""),
            "Sasia": row.get("Sasia", ""),
            "Monedha_Qarte": row.get("Monedha_Qarte", "ALL / Lek"),
            "Monedha": row.get("Monedha", "ALL"),
            "Kursi": row.get("Kursi", "1"),
            "Ka_Valute": row.get("Ka_Valute", "Jo"),
            "Cmimi_pa_TVSH_ALL": row.get("Cmimi_pa_TVSH_ALL", row.get("Cmimi_pa_TVSH", "")),
            "Cmimi_pa_TVSH_ne_Monedhe": row.get("Cmimi_pa_TVSH_ne_Monedhe", ""),
            "Vlera_pa_TVSH_ALL": row.get("Vlera_pa_TVSH_ALL", row.get("Vlera_pa_TVSH", "")),
            "Vlera_pa_TVSH_ne_Monedhe": row.get("Vlera_pa_TVSH_ne_Monedhe", ""),
            "Norma_TVSH": row.get("Norma_TVSH", ""),
            "TVSH_ALL": row.get("TVSH_ALL", row.get("TVSH", "")),
            "TVSH_ne_Monedhe": row.get("TVSH_ne_Monedhe", ""),
            "Vlera_me_TVSH_ALL": row.get("Vlera_me_TVSH_ALL", row.get("Vlera_me_TVSH", "")),
            "Vlera_me_TVSH_ne_Monedhe": row.get("Vlera_me_TVSH_ne_Monedhe", ""),
            "Kategoria_TVSH": row.get("Tipi_TVSH") or _vat_label(row),
            "FIC": row.get("FIC", ""),
            "IIC": row.get("IIC", ""),
        })
    return out


def export_invoice_package(*, summary_rows: list[dict[str, str]], item_rows: list[dict[str, str]], prefix: str) -> dict[str, str]:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_prefix = "".join(c for c in prefix if c.isalnum() or c in ("-", "_"))[:70]

    # Clean even if older code or a raw flatten row reaches this function.
    direction_hint = "PURCHASES" if "PURCHASE" in safe_prefix.upper() else ("SALES" if "SALES" in safe_prefix.upper() else "")
    summary_rows = _clean_summary_rows(summary_rows, direction_hint=direction_hint)
    item_rows = _clean_item_rows(item_rows, direction_hint=direction_hint)

    summary_csv = EXPORT_DIR / f"{safe_prefix}_summary_{timestamp}.csv"
    summary_xlsx = EXPORT_DIR / f"{safe_prefix}_summary_{timestamp}.xlsx"
    items_csv = EXPORT_DIR / f"{safe_prefix}_items_{timestamp}.csv"
    items_xlsx = EXPORT_DIR / f"{safe_prefix}_items_{timestamp}.xlsx"
    purchases_xlsx = EXPORT_DIR / f"{safe_prefix}_blerje_kontabel_{timestamp}.xlsx"
    combined_xlsx = EXPORT_DIR / f"{safe_prefix}_complete_{timestamp}.xlsx"

    summary_rows = sorted(summary_rows, key=_sort_key)
    item_rows = sorted(item_rows, key=_sort_key)
    purchase_rows = _accounting_purchase_rows(item_rows)

    _write_csv(summary_rows, summary_csv, preferred_columns=SUMMARY_COLUMN_ORDER)
    _write_csv(item_rows, items_csv, preferred_columns=ITEM_COLUMN_ORDER)

    summary_df = pd.DataFrame(summary_rows if summary_rows else [{"Info": "Nuk u gjeten fatura."}])
    if summary_rows:
        summary_df = summary_df.reindex(columns=_ordered_columns(summary_rows, SUMMARY_COLUMN_ORDER))
        summary_df = _numberify_columns(summary_df, ["Totali", "Pa_TVSH"])

    items_df = pd.DataFrame(item_rows if item_rows else [{"Info": "Nuk u gjeten artikuj."}])
    if item_rows:
        items_df = items_df.reindex(columns=_ordered_columns(item_rows, ITEM_COLUMN_ORDER))
        items_df = _numberify_columns(items_df, ["Sasia", "Cmimi_pa_TVSH", "Cmimi_me_TVSH", "Vlera_pa_TVSH", "Norma_TVSH", "TVSH", "Vlera_me_TVSH", "Kursi", "Cmimi_pa_TVSH_ALL", "Cmimi_pa_TVSH_ne_Monedhe", "Cmimi_me_TVSH_ALL", "Cmimi_me_TVSH_ne_Monedhe", "Vlera_pa_TVSH_ALL", "Vlera_pa_TVSH_ne_Monedhe", "TVSH_ALL", "TVSH_ne_Monedhe", "Vlera_me_TVSH_ALL", "Vlera_me_TVSH_ne_Monedhe"])

    purchase_df = pd.DataFrame(purchase_rows if purchase_rows else [{"Info": "Nuk u gjeten rreshta blerjesh me artikuj."}])
    if purchase_rows:
        purchase_order = [
            "Data", "Nr_Fature", "Periudha_Sherbimit", "Sherbimi_Nga", "Sherbimi_Deri", "Muaji_Sherbimit", "Ndryshon_Nga_Data_Fatures", "Ka_Periudhe_Sherbimi",
            "Furnitor_NIPT", "Furnitor", "Bleres_NIPT", "Bleres", "Rreshti",
            "Artikulli", "Sasia",
            "Cmimi_pa_TVSH_ALL", "Cmimi_pa_TVSH_ne_Monedhe",
            "Vlera_pa_TVSH_ALL", "Vlera_pa_TVSH_ne_Monedhe",
            "Norma_TVSH", "TVSH_ALL", "TVSH_ne_Monedhe",
            "Vlera_me_TVSH_ALL", "Vlera_me_TVSH_ne_Monedhe",
            "Monedha_Qarte", "Monedha", "Kursi", "Ka_Valute", "Kategoria_TVSH", "FIC", "IIC",
        ]
        purchase_df = purchase_df.reindex(columns=purchase_order)
        purchase_df = _numberify_columns(purchase_df, ["Sasia", "Cmimi_pa_TVSH_ALL", "Cmimi_pa_TVSH_ne_Monedhe", "Vlera_pa_TVSH_ALL", "Vlera_pa_TVSH_ne_Monedhe", "Norma_TVSH", "TVSH_ALL", "TVSH_ne_Monedhe", "Vlera_me_TVSH_ALL", "Vlera_me_TVSH_ne_Monedhe", "Kursi"])

    with pd.ExcelWriter(combined_xlsx, engine="openpyxl") as writer:
        summary_df.to_excel(writer, sheet_name="Faturat", index=False)
        items_df.to_excel(writer, sheet_name="Artikujt", index=False)
        if purchase_rows:
            purchase_df.to_excel(writer, sheet_name="Blerje_Kontabel", index=False)

        # Invoice control sheet: totals stay grouped by FIC/invoice, not by VAT status.
        if item_rows:
            control = items_df.copy()
            for col in ["Vlera_pa_TVSH", "TVSH", "Vlera_me_TVSH"]:
                if col in control.columns:
                    control[col] = pd.to_numeric(control[col], errors="coerce").fillna(0)
            group_cols = [c for c in ["Drejtimi", "Data_Fatures", "Nr_Fatures", "Shitesi_NIPT", "Shitesi_Emri", "Bleresi_NIPT", "Bleresi_Emri", "FIC"] if c in control.columns]
            sum_cols = [c for c in ["Vlera_pa_TVSH", "TVSH", "Vlera_me_TVSH"] if c in control.columns]
            if group_cols and sum_cols:
                by_invoice = control.groupby(group_cols, dropna=False)[sum_cols].sum().reset_index()
                by_invoice.to_excel(writer, sheet_name="Kontroll_Fatura", index=False)

        # VAT totals are useful, but kept as a separate check sheet so they do not disturb item order.
        if item_rows and "Tipi_TVSH" in items_df.columns:
            totals = items_df.copy()
            for col in ["Vlera_pa_TVSH", "TVSH", "Vlera_me_TVSH"]:
                if col in totals.columns:
                    totals[col] = pd.to_numeric(totals[col], errors="coerce").fillna(0)
            group_cols = [c for c in ["Drejtimi", "Tipi_TVSH"] if c in totals.columns]
            sum_cols = [c for c in ["Vlera_pa_TVSH", "TVSH", "Vlera_me_TVSH"] if c in totals.columns]
            if group_cols and sum_cols:
                totals.groupby(group_cols, dropna=False)[sum_cols].sum().reset_index().to_excel(writer, sheet_name="Totale_TVSH", index=False)

        _apply_excel_layout(writer, writer.book.sheetnames)

    summary_df.to_excel(summary_xlsx, index=False)
    items_df.to_excel(items_xlsx, index=False)
    if purchase_rows:
        with pd.ExcelWriter(purchases_xlsx, engine="openpyxl") as writer:
            purchase_df.to_excel(writer, sheet_name="Blerje_Kontabel", index=False)
            _apply_excel_layout(writer, writer.book.sheetnames)

    # Default buttons remain compatible. For purchases, the main Excel now opens
    # the clean complete workbook instead of a raw-looking article table.
    preferred_csv = items_csv if item_rows else summary_csv
    preferred_xlsx = combined_xlsx
    return {
        "csv": str(preferred_csv),
        "xlsx": str(preferred_xlsx),
        "complete_xlsx": str(combined_xlsx),
        "summary_csv": str(summary_csv),
        "summary_xlsx": str(summary_xlsx),
        "items_csv": str(items_csv),
        "items_xlsx": str(items_xlsx),
        "purchases_xlsx": str(purchases_xlsx) if purchase_rows else "",
    }


def _signed_soap_for_request(request_el: etree._Element, bundle: CertificateBundle) -> bytes:
    signed = sign_request_element(request_el, bundle)
    try:
        verify_signed_request_locally(signed, bundle)
    except Exception as exc:
        raise ValueError(f"Firma digjitale nuk verifikohet lokalisht para dergimit: {exc}") from exc
    soap_xml = wrap_soap_envelope(signed)
    try:
        verify_signed_soap_bytes_locally(soap_xml, bundle)
    except Exception as exc:
        raise ValueError(f"Firma digjitale prishet pas krijimit te SOAP-it final: {exc}") from exc
    return soap_xml


def _fetch_detail_by_fic(
    *,
    profile: dict[str, Any],
    bundle: CertificateBundle,
    direction: str,
    fic: str,
) -> tuple[dict[str, Any], Path, Path]:
    request_el = build_get_invoices_xml(
        nipt=profile["nipt"],
        direction=direction,
        fic=fic,
    )
    soap_xml = _signed_soap_for_request(request_el, bundle)
    req_path = save_debug_request(soap_xml, f"{profile['nipt']}_{direction}_FIC_{fic[:8]}")
    try:
        response = post_soap(
            profile["service_url"],
            soap_xml,
            read_timeout=SOAP_DETAIL_READ_TIMEOUT,
            retries=SOAP_DETAIL_RETRIES,
        )
    except requests.exceptions.RequestException as exc:
        resp_path = EXPORT_DIR / f"{profile['nipt']}_{direction}_FIC_{fic[:8]}_response_TIMEOUT_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        resp_path.write_text(str(exc), encoding="utf-8")
        return {
            "ok": False,
            "fic": fic,
            "status_code": "TIMEOUT/CONNECTION",
            "raw_preview": str(exc)[:1000],
        }, req_path, resp_path

    resp_path = EXPORT_DIR / f"{profile['nipt']}_{direction}_FIC_{fic[:8]}_response_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.xml"
    resp_path.write_bytes(response.content)
    if not response.ok:
        return {
            "ok": False,
            "fic": fic,
            "status_code": response.status_code,
            "raw_preview": response.text[:1000],
        }, req_path, resp_path
    parsed = parse_invoice_response(response.content, direction=direction)
    return {
        "ok": True,
        "fic": fic,
        "status_code": response.status_code,
        "invoice_rows": parsed["invoice_rows"],
        "item_rows": parsed["item_rows"],
        "items": len(parsed["item_rows"]),
        "raw_preview": response.text[:500],
    }, req_path, resp_path


def _row_key(row: dict[str, Any]) -> str:
    """Stable key used to merge pages without duplicating invoices."""
    return "|".join(str(row.get(k, "")).strip() for k in [
        "FIC", "Fatura_FIC", "IIC", "Fatura_IIC", "Data_Fatures", "Fatura_IssueDateTime", "Nr_Fatures", "Fatura_InvOrdNum"
    ])


def _merge_unique_rows(target: list[dict[str, str]], incoming: list[dict[str, str]], seen: set[str]) -> int:
    added = 0
    for row in incoming:
        key = _row_key(row)
        if not key.strip("|"):
            key = str(len(target)) + "|" + str(row)
        if key in seen:
            continue
        seen.add(key)
        target.append(row)
        added += 1
    return added


def _make_zip(paths: list[Path], prefix: str, label: str) -> str:
    existing = [Path(x) for x in paths if x and Path(x).exists()]
    if not existing:
        return ""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    safe_prefix = "".join(c for c in prefix if c.isalnum() or c in ("-", "_"))[:70]
    out = EXPORT_DIR / f"{safe_prefix}_{label}_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        used: set[str] = set()
        for path in existing:
            name = path.name
            if name in used:
                name = f"{path.stem}_{uuid.uuid4().hex[:6]}{path.suffix}"
            used.add(name)
            zf.write(path, arcname=name)
    return str(out)


def _parse_xml_blobs_to_exports(xml_blobs: list[tuple[str, bytes]], *, direction: str, prefix: str, include_rows: bool = False) -> dict[str, Any]:
    """Parse one or many response XML files and export one clean workbook.

    This is the second stage of the XML-first workflow: first collect XML pages,
    then parse locally without touching Tatime again.
    """
    all_summary: list[dict[str, str]] = []
    all_items: list[dict[str, str]] = []
    seen: set[str] = set()
    file_results: list[dict[str, Any]] = []
    fics: list[str] = []

    for name, content in xml_blobs:
        try:
            parsed = parse_invoice_response(content, direction=direction)
            rows = parsed.get("invoice_rows", [])
            items = parsed.get("item_rows", [])
            added = _merge_unique_rows(all_summary, rows, seen)
            all_items.extend(items)
            fics.extend(parsed.get("fics", []))
            file_results.append({"file": name, "ok": True, "rows": len(rows), "added": added, "items": len(items)})
        except Exception as exc:
            file_results.append({"file": name, "ok": False, "error": str(exc)[:1000]})

    # Preserve first occurrence order and avoid duplicated FIC detail requests later.
    fics = list(dict.fromkeys([x for x in fics if x]))
    exports = export_invoice_package(summary_rows=all_summary, item_rows=all_items, prefix=prefix)
    result = {
        "ok": True,
        "direction": direction,
        "rows": len(all_summary),
        "item_rows": len(all_items),
        "fics": fics,
        "files_parsed": len(xml_blobs),
        "file_results": file_results[:50],
        "file_errors_count": sum(1 for r in file_results if not r.get("ok")),
        "exports": exports,
        "message": f"U parse-uan {len(all_summary)} fatura nga XML/ZIP pa thirrur Tatimet.",
    }
    if include_rows:
        result["summary_rows"] = all_summary
        result["item_detail_rows"] = all_items
    return result


def parse_xml_upload_to_exports(file_bytes: bytes, filename: str, *, direction: str = "PURCHASES", include_rows: bool = False) -> dict[str, Any]:
    direction = _normalize_invoice_direction(direction)
    filename = filename or "uploaded.xml"
    xml_blobs: list[tuple[str, bytes]] = []
    lower = filename.lower()
    if lower.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if info.filename.lower().endswith(".xml"):
                    xml_blobs.append((Path(info.filename).name, zf.read(info)))
    else:
        xml_blobs.append((filename, file_bytes))
    if not xml_blobs:
        raise ValueError("Nuk u gjet asnje XML brenda file-it te ngarkuar.")
    prefix = f"UPLOADED_{direction}"
    return _parse_xml_blobs_to_exports(xml_blobs, direction=direction, prefix=prefix, include_rows=include_rows)


def _fetch_invoices_single(
    *,
    profile: dict[str, Any],
    bundle: CertificateBundle,
    date_from: str,
    date_to: str,
    direction: str,
    dry_run: bool = False,
    fetch_details: bool = True,
    max_details: int = 0,
    max_pages: int = SOAP_MAX_PAGES,
    include_rows: bool = False,
    progress_cb=None,
) -> dict[str, Any]:
    """Fetch invoices in an XML-first, paginated way.

    V5.13 change:
    - first collect raw XML pages from Tatime;
    - then parse them locally;
    - details by FIC are optional and not limited to 50 anymore unless the user sets a limit.

    This avoids browser/Railway JSON timeouts for large companies and prevents
    losing invoices after page 1.
    """
    max_pages = max(1, int(max_pages or SOAP_MAX_PAGES))
    request_paths: list[Path] = []
    response_paths: list[Path] = []
    page_reports: list[dict[str, Any]] = []
    all_summary: list[dict[str, str]] = []
    all_items: list[dict[str, str]] = []
    all_fics: list[str] = []
    seen: set[str] = set()
    first_request_path: Path | None = None
    first_response_path: Path | None = None

    for page in range(1, max_pages + 1):
        request_el = build_get_invoices_xml(
            nipt=profile["nipt"],
            date_from=date_from,
            date_to=date_to,
            direction=direction,
            operator_code=profile.get("operator_code", ""),
            business_unit_code=profile.get("business_unit_code", ""),
            software_code=profile.get("software_code", ""),
            page=page,
        )
        soap_xml = _signed_soap_for_request(request_el, bundle)
        req_path = save_debug_request(soap_xml, f"{profile['nipt']}_{direction}_page_{page:04d}")
        request_paths.append(req_path)
        if first_request_path is None:
            first_request_path = req_path

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "direction": direction,
                "message": "U gjenerua XML i nenshkruar. Nuk u dergua te Tatimet sepse dry_run=True.",
                "request_xml": str(req_path),
                "certificate": bundle.info.__dict__,
            }

        try:
            response = post_soap(
                profile["service_url"],
                soap_xml,
                read_timeout=SOAP_READ_TIMEOUT,
                retries=SOAP_MAIN_RETRIES,
            )
        except requests.exceptions.RequestException as exc:
            err_path = EXPORT_DIR / f"{profile['nipt']}_{direction}_page_{page:04d}_response_ERROR_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            err_path.write_text(str(exc), encoding="utf-8")
            page_reports.append({"page": page, "ok": False, "status_code": "TIMEOUT/CONNECTION", "error": str(exc)[:1000]})
            if page == 1:
                return {
                    "ok": False,
                    "direction": direction,
                    "status_code": "TIMEOUT/CONNECTION",
                    "request_xml": str(first_request_path or req_path),
                    "response_xml": str(err_path),
                    "raw_preview": str(exc)[:1500],
                    "message": "Tatimet nuk kthyen pergjigje ne kohe. Per subjekte masive perdor periudha me te shkurtra ose vetem XML/summary.",
                }
            break

        resp_path = EXPORT_DIR / f"{profile['nipt']}_{direction}_page_{page:04d}_response_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.xml"
        resp_path.write_bytes(response.content)
        response_paths.append(resp_path)
        if first_response_path is None:
            first_response_path = resp_path

        if not response.ok or not response.content:
            page_reports.append({"page": page, "ok": False, "status_code": response.status_code, "rows": 0})
            if page == 1:
                return {
                    "ok": response.ok,
                    "direction": direction,
                    "status_code": response.status_code,
                    "request_xml": str(first_request_path or req_path),
                    "response_xml": str(resp_path),
                    "raw_preview": response.text[:1500],
                    "message": "Përgjigjja e Tatimeve nuk ishte OK.",
                }
            break

        parsed = parse_invoice_response(response.content, direction=direction)
        rows = parsed.get("invoice_rows", [])
        items = parsed.get("item_rows", [])
        new_added = _merge_unique_rows(all_summary, rows, seen)
        if items:
            all_items.extend(items)
        all_fics.extend(parsed.get("fics", []))
        page_reports.append({
            "page": page,
            "ok": True,
            "status_code": response.status_code,
            "reported_count": parsed.get("reported_count"),
            "rows_in_page": len(rows),
            "new_rows": new_added,
            "items_in_page": len(items),
        })
        if progress_cb:
            try:
                progress_cb({
                    "phase": "xml_pages",
                    "direction": direction,
                    "page": page,
                    "pages_done": len(response_paths),
                    "rows_in_page": len(rows),
                    "new_rows": new_added,
                    "rows_total": len(all_summary),
                })
            except Exception:
                pass

        # Stop rules:
        # - empty page means no more data;
        # - duplicate-only page means the server is ignoring Page or there is no next page;
        # - fewer than 100 rows normally means last page in DPT pagination.
        if not rows:
            break
        if page > 1 and new_added == 0:
            break
        if len(rows) < 100:
            break

    all_fics = list(dict.fromkeys([fic for fic in all_fics if fic]))
    raw_xml_zip = _make_zip(response_paths, f"{profile['nipt']}_{direction}", "raw_xml_pages")
    raw_request_zip = _make_zip(request_paths, f"{profile['nipt']}_{direction}", "requests")

    result: dict[str, Any] = {
        "ok": True,
        "direction": direction,
        "status_code": 200,
        "request_xml": str(first_request_path or ""),
        "response_xml": str(first_response_path or ""),
        "raw_xml_zip": raw_xml_zip,
        "raw_request_zip": raw_request_zip,
        "xml_pages": len(response_paths),
        "page_reports": page_reports[:20],
        "page_reports_count": len(page_reports),
        "raw_preview": "\n".join([f"Page {r.get('page')}: {r.get('new_rows', r.get('rows_in_page', 0))} fatura" for r in page_reports[:20]]),
        "invoice_count": len(all_summary),
        "reported_count": sum(int(r.get("rows_in_page") or 0) for r in page_reports if r.get("ok")),
        "rows": len(all_summary),
        "item_rows": len(all_items),
        "message": f"U morën XML-të dhe u parse-uan {len(all_summary)} fatura nga {len(response_paths)} faqe.",
    }

    if not all_summary:
        result["message"] = "Nuk u gjeten fatura per kete periudhe/lloj."
        result["exports"] = export_invoice_package(summary_rows=[], item_rows=[], prefix=f"{profile['nipt']}_{direction}")
        return result

    # Details by FIC are the slow part. Default max_details=0 now means no limit,
    # but only when user explicitly turns fetch_details ON.
    detail_errors: list[dict[str, Any]] = []
    detail_response_paths: list[Path] = []
    detail_request_paths: list[Path] = []
    details_checked = 0
    details_skipped = 0
    if all_fics and fetch_details:
        fics_to_check = list(all_fics)
        if max_details and max_details > 0:
            fics_to_check = fics_to_check[:max_details]
            details_skipped = max(0, len(all_fics) - len(fics_to_check))
        detail_summary_by_fic: dict[str, dict[str, str]] = {}
        detail_items: list[dict[str, str]] = []
        for fic in fics_to_check:
            details_checked += 1
            try:
                detail, detail_req, detail_resp = _fetch_detail_by_fic(
                    profile=profile, bundle=bundle, direction=direction, fic=fic
                )
                detail_request_paths.append(detail_req)
                detail_response_paths.append(detail_resp)
            except Exception as exc:
                detail = {
                    "ok": False,
                    "fic": fic,
                    "status_code": "LOCAL_ERROR",
                    "raw_preview": str(exc)[:1000],
                }
            if not detail.get("ok"):
                detail_errors.append(detail)
                continue
            for inv_row in detail.get("invoice_rows", []):
                fic_key = inv_row.get("Fatura_FIC") or inv_row.get("FIC") or fic
                inv_row["Rend_Fature"] = str(details_checked)
                detail_summary_by_fic[fic_key] = inv_row
            for item_row in detail.get("item_rows", []):
                item_row["Rend_Fature"] = str(details_checked)
                detail_items.append(item_row)
            if progress_cb and (details_checked == 1 or details_checked % 10 == 0 or details_checked == len(fics_to_check)):
                try:
                    progress_cb({
                        "phase": "fic_details",
                        "direction": direction,
                        "details_checked": details_checked,
                        "details_total": len(fics_to_check),
                        "detail_errors": len(detail_errors),
                        "item_rows_total": len(detail_items),
                    })
                except Exception:
                    pass

        if detail_summary_by_fic:
            merged_summary = []
            for row in all_summary:
                fic_key = row.get("Fatura_FIC", "") or row.get("FIC", "")
                merged_summary.append(detail_summary_by_fic.get(fic_key, row))
            all_summary = merged_summary
        if detail_items:
            all_items = detail_items
        if detail_response_paths:
            result["detail_xml_zip"] = _make_zip(detail_response_paths, f"{profile['nipt']}_{direction}", "detail_xml_fic")
            result["detail_request_zip"] = _make_zip(detail_request_paths, f"{profile['nipt']}_{direction}", "detail_requests")

    if all_fics and not fetch_details:
        details_skipped = len(all_fics)
        result["details_note"] = "Artikujt/FIC nuk u morën. Kjo është mënyra e duhur për volum masiv: merret XML/summary shpejt, parsing bëhet lokalisht."

    result["details_checked"] = details_checked
    result["details_skipped"] = details_skipped
    result["detail_timeout_seconds"] = SOAP_DETAIL_READ_TIMEOUT
    result["detail_retries"] = SOAP_DETAIL_RETRIES
    result["detail_errors"] = detail_errors[:10]
    result["detail_errors_count"] = len(detail_errors)
    result["rows"] = len(all_summary)
    result["item_rows"] = len(all_items)
    if all_items:
        result["message"] = f"U eksportuan {len(all_summary)} fatura dhe {len(all_items)} rreshta artikujsh."
    elif not fetch_details:
        result["message"] = f"U eksportuan {len(all_summary)} fatura nga XML/summary. Artikujt/FIC u lanë të fikur për volum masiv."
    elif details_skipped:
        result["message"] = f"U eksportuan {len(all_summary)} fatura. U kontrolluan {details_checked} FIC; {details_skipped} u lanë pa detaje."
    else:
        result["message"] = f"U eksportuan {len(all_summary)} fatura. Artikujt nuk u kthyen nga FIC për këtë periudhë/lloj."
    result["exports"] = export_invoice_package(
        summary_rows=all_summary,
        item_rows=all_items,
        prefix=f"{profile['nipt']}_{direction}",
    )
    if include_rows:
        result["summary_rows"] = all_summary
        result["item_detail_rows"] = all_items
    return result

def fetch_invoices(
    *,
    profile: dict[str, Any],
    password: str,
    date_from: str,
    date_to: str,
    direction: str,
    dry_run: bool = False,
    fetch_details: bool = True,
    max_details: int = 0,
    max_pages: int = SOAP_MAX_PAGES,
    include_rows: bool = False,
    progress_cb=None,
) -> dict[str, Any]:
    bundle = load_certificate_from_encrypted_file(profile["certificate_path"], password)
    direction = (direction or "SALES").strip().upper()

    if direction == "ALL":
        results = [
            _fetch_invoices_single(
                profile=profile,
                bundle=bundle,
                date_from=date_from,
                date_to=date_to,
                direction="SALES",
                dry_run=dry_run,
                fetch_details=fetch_details,
                max_details=max_details,
                max_pages=max_pages,
                include_rows=include_rows,
                progress_cb=progress_cb,
            ),
            _fetch_invoices_single(
                profile=profile,
                bundle=bundle,
                date_from=date_from,
                date_to=date_to,
                direction="PURCHASES",
                dry_run=dry_run,
                fetch_details=fetch_details,
                max_details=max_details,
                max_pages=max_pages,
                include_rows=include_rows,
                progress_cb=progress_cb,
            ),
        ]
        return {
            "ok": all(bool(r.get("ok")) for r in results),
            "direction": "ALL",
            "message": "U ekzekutuan dy kerkesa: SALES dhe PURCHASES.",
            "results": results,
            "raw_preview": "\n\n".join(f"{r.get('direction')}: {r.get('raw_preview', r.get('message', ''))}" for r in results),
        }

    return _fetch_invoices_single(
        profile=profile,
        bundle=bundle,
        date_from=date_from,
        date_to=date_to,
        direction=_normalize_invoice_direction(direction),
        dry_run=dry_run,
        fetch_details=fetch_details,
        max_details=max_details,
        max_pages=max_pages,
        include_rows=include_rows,
        progress_cb=progress_cb,
    )
