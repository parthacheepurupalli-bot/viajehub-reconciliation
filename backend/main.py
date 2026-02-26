"""
main.py  —  FastAPI backend for ViajeHub Settlement Reconciliation Tool
"""

from __future__ import annotations

import io
import csv
import json
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from reconciler import reconcile, ReconciliationReport

app = FastAPI(
    title="ViajeHub Settlement Reconciliation API",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── API Routes ────────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {"status": "ok", "service": "ViajeHub Reconciliation API"}


@app.post("/api/reconcile")
async def reconcile_endpoint(
    transactions: UploadFile = File(..., description="Internal transactions CSV"),
    settlements:  UploadFile = File(..., description="Processor settlements CSV"),
):
    """
    Upload two CSV files and receive a full reconciliation report.
    """
    if not transactions.filename.endswith(".csv"):
        raise HTTPException(400, "transactions file must be a CSV")
    if not settlements.filename.endswith(".csv"):
        raise HTTPException(400, "settlements file must be a CSV")

    txn_text  = (await transactions.read()).decode("utf-8-sig")   # strip BOM
    sett_text = (await settlements.read()).decode("utf-8-sig")

    try:
        report: ReconciliationReport = reconcile(txn_text, sett_text)
    except Exception as exc:
        raise HTTPException(500, f"Reconciliation failed: {exc}") from exc

    return JSONResponse(content=asdict(report))


@app.post("/api/export-csv")
async def export_csv(
    transactions: UploadFile = File(...),
    settlements:  UploadFile = File(...),
):
    """Export reconciliation discrepancies as a downloadable CSV."""
    txn_text  = (await transactions.read()).decode("utf-8-sig")
    sett_text = (await settlements.read()).decode("utf-8-sig")

    report = reconcile(txn_text, sett_text)

    output = io.StringIO()
    fieldnames = [
        "transaction_id", "booking_id", "customer_ref", "timestamp",
        "amount", "currency", "country", "payment_method", "processor",
        "txn_status", "amount_usd", "settlement_id", "settlement_date",
        "gross_amount", "fee_amount", "net_amount", "settlement_currency",
        "gross_amount_usd", "net_amount_usd",
        "recon_status", "amount_diff_usd", "expected_fee_usd",
        "actual_fee_usd", "fee_diff_usd", "suggested_cause",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(report.transactions)

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=reconciliation_report.csv"},
    )


# ── Static frontend (local dev only — Vercel CDN handles this in production) ──

import os
static_dir = Path(__file__).parent / "static"
if static_dir.exists() and not os.environ.get("VERCEL"):
    app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")


# ── Dev entrypoint ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
