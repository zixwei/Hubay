"""CSP report ingestion route (main.py split, move-only).

Moved verbatim from app/main.py: POST /csp-report, the smallest
(1-route) prefix in the PR1 inventory. No behavior change; the
store instance is re-exported from app.main for the existing
test import surface.
"""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import security_headers as _security_headers

router = APIRouter()

_csp_report_store = _security_headers.CSPReportStore()


@router.post("/csp-report", include_in_schema=False)
async def _csp_report(request: Request):
    # Stream with a hard cap; Content-Length is not trusted.
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > _security_headers.CSP_REPORT_MAX_BYTES:
            break
    tenant_key = "anon"
    origin = request.headers.get("origin") or ""
    if origin:
        from urllib.parse import urlsplit as _urlsplit

        tenant_key = (_urlsplit(origin).hostname or "anon")[:128]
    status, payload = _csp_report_store.ingest(
        body,
        client_ip=request.client.host if request.client else "unknown",
        tenant_key=tenant_key)
    return JSONResponse(payload, status_code=status)
