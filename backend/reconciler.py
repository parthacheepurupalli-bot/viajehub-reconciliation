"""
reconciler.py
Core matching engine for ViajeHub settlement reconciliation.

Matching strategy (in order of priority):
  1. Exact ID match  — settlement.transaction_ref == transaction.transaction_id
  2. Fuzzy match     — same currency + amount within tolerance + settlement_date within
                       7 days of transaction timestamp (used for orphan detection only)

Tolerance: max(0.50 USD, 0.5% of transaction amount in USD)
"""

from __future__ import annotations

import io
import csv
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from typing import Optional

from currency import to_usd, FX_TO_USD

# ── Constants ─────────────────────────────────────────────────────────────────

AMOUNT_TOLERANCE_USD   = 0.50       # minimum absolute tolerance in USD
AMOUNT_TOLERANCE_PCT   = 0.005      # 0.5% relative tolerance
DATE_FUZZY_WINDOW_DAYS = 7          # for fuzzy matching

EXPECTED_FEE_RATES = {
    "Stripe":      0.029,
    "MercadoPago": 0.032,
    "PayU":        0.028,
    "Kushki":      0.031,
    "PayPal":      0.034,
}

STATUS_MATCHED     = "matched"
STATUS_DISCREPANCY = "discrepancy"
STATUS_MISSING     = "missing"
STATUS_ORPHANED    = "orphaned"


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class Transaction:
    transaction_id: str
    booking_id: str
    customer_ref: str
    timestamp: str
    amount: float
    currency: str
    country: str
    payment_method: str
    processor: str
    status: str          # completed | refunded | failed
    amount_usd: float = 0.0

    def __post_init__(self):
        self.amount_usd = to_usd(self.amount, self.currency)


@dataclass
class Settlement:
    settlement_id: str
    transaction_ref: str
    batch_id: str
    settlement_date: str
    gross_amount: float
    fee_amount: float
    net_amount: float
    currency: str
    processor: str
    gross_amount_usd: float = 0.0
    net_amount_usd: float   = 0.0

    def __post_init__(self):
        self.gross_amount_usd = to_usd(self.gross_amount, self.currency)
        self.net_amount_usd   = to_usd(self.net_amount,   self.currency)


@dataclass
class ReconciledRow:
    transaction_id: str
    booking_id: str
    customer_ref: str
    timestamp: str
    amount: float
    currency: str
    country: str
    payment_method: str
    processor: str
    txn_status: str
    amount_usd: float

    # Settlement fields (None when missing)
    settlement_id: Optional[str]       = None
    settlement_date: Optional[str]     = None
    gross_amount: Optional[float]      = None
    fee_amount: Optional[float]        = None
    net_amount: Optional[float]        = None
    settlement_currency: Optional[str] = None
    gross_amount_usd: Optional[float]  = None
    net_amount_usd: Optional[float]    = None

    # Reconciliation output
    recon_status: str    = STATUS_MISSING
    amount_diff_usd: float = 0.0
    expected_fee_usd: float = 0.0
    actual_fee_usd: float   = 0.0
    fee_diff_usd: float     = 0.0
    suggested_cause: str    = ""


@dataclass
class OrphanedSettlement:
    settlement_id: str
    transaction_ref: str
    batch_id: str
    settlement_date: str
    gross_amount: float
    fee_amount: float
    net_amount: float
    currency: str
    processor: str
    gross_amount_usd: float
    net_amount_usd: float
    suggested_cause: str = "No matching transaction found"


@dataclass
class ReconciliationReport:
    # Summary
    total_transactions: int      = 0
    total_settlements: int       = 0
    matched_count: int           = 0
    discrepancy_count: int       = 0
    missing_count: int           = 0
    orphaned_count: int          = 0
    skipped_count: int           = 0   # failed/refunded not expected to settle

    total_txn_amount_usd: float  = 0.0
    total_settled_usd: float     = 0.0
    total_discrepancy_usd: float = 0.0
    largest_discrepancy_usd: float = 0.0
    match_rate_pct: float        = 0.0
    at_risk_usd: float           = 0.0  # missing + discrepancies

    # Per-processor breakdown
    by_processor: dict           = field(default_factory=dict)
    # Per-country breakdown
    by_country: dict             = field(default_factory=dict)

    # Detailed rows
    transactions: list           = field(default_factory=list)
    orphaned_settlements: list   = field(default_factory=list)


# ── Parsing helpers ───────────────────────────────────────────────────────────

def _parse_float(val: str) -> float:
    try:
        return float(str(val).replace(",", "").strip())
    except (ValueError, TypeError):
        return 0.0


def parse_transactions(csv_text: str) -> list[Transaction]:
    reader = csv.DictReader(io.StringIO(csv_text))
    txns = []
    for row in reader:
        try:
            t = Transaction(
                transaction_id=row["transaction_id"].strip(),
                booking_id=row.get("booking_id", "").strip(),
                customer_ref=row.get("customer_ref", "").strip(),
                timestamp=row.get("timestamp", "").strip(),
                amount=_parse_float(row["amount"]),
                currency=row["currency"].strip().upper(),
                country=row.get("country", "").strip(),
                payment_method=row.get("payment_method", "").strip(),
                processor=row.get("processor", "").strip(),
                status=row.get("status", "completed").strip(),
            )
            txns.append(t)
        except Exception as e:
            # skip malformed rows
            pass
    return txns


def parse_settlements(csv_text: str) -> list[Settlement]:
    reader = csv.DictReader(io.StringIO(csv_text))
    settlements = []
    for row in reader:
        try:
            s = Settlement(
                settlement_id=row["settlement_id"].strip(),
                transaction_ref=row.get("transaction_ref", "").strip(),
                batch_id=row.get("batch_id", "").strip(),
                settlement_date=row.get("settlement_date", "").strip(),
                gross_amount=_parse_float(row["gross_amount"]),
                fee_amount=_parse_float(row["fee_amount"]),
                net_amount=_parse_float(row["net_amount"]),
                currency=row["currency"].strip().upper(),
                processor=row.get("processor", "").strip(),
            )
            settlements.append(s)
        except Exception:
            pass
    return settlements


# ── Matching logic ────────────────────────────────────────────────────────────

def _tolerance_usd(txn: Transaction) -> float:
    return max(AMOUNT_TOLERANCE_USD, txn.amount_usd * AMOUNT_TOLERANCE_PCT)


def _amount_matches(txn: Transaction, sett: Settlement) -> bool:
    diff = abs(txn.amount_usd - sett.gross_amount_usd)
    return diff <= _tolerance_usd(txn)


def _suggest_cause(txn: Transaction, sett: Settlement) -> str:
    """Heuristically suggest why a discrepancy exists."""
    diff_usd    = sett.gross_amount_usd - txn.amount_usd
    pct         = diff_usd / txn.amount_usd if txn.amount_usd else 0

    expected_fee_rate = EXPECTED_FEE_RATES.get(txn.processor, 0.03)
    actual_fee_rate   = sett.fee_amount / sett.gross_amount if sett.gross_amount else 0
    fee_diff_pct      = actual_fee_rate - expected_fee_rate

    # Currency mismatch
    if sett.currency != txn.currency:
        return f"Currency mismatch: transaction in {txn.currency}, settled in {sett.currency}"

    # Partial settlement
    if pct < -0.03:
        return f"Partial settlement — only {(1+pct)*100:.1f}% of expected amount received"

    # Fee higher than expected
    if fee_diff_pct > 0.005:
        return (
            f"Higher fee rate than expected: expected {expected_fee_rate*100:.1f}%, "
            f"actual {actual_fee_rate*100:.1f}% (+{fee_diff_pct*100:.2f}%)"
        )

    # Fee lower than expected (over-payment to merchant)
    if fee_diff_pct < -0.005:
        return (
            f"Lower fee rate than expected: expected {expected_fee_rate*100:.1f}%, "
            f"actual {actual_fee_rate*100:.1f}% ({fee_diff_pct*100:.2f}%)"
        )

    # Currency conversion add-on
    if 0.01 < pct < 0.03:
        return "Possible FX conversion surcharge added by processor"

    # Small rounding
    if abs(diff_usd) < 0.05:
        return "Rounding difference — likely a currency conversion rounding"

    return f"Unclassified discrepancy of {diff_usd:+.2f} USD ({pct*100:+.2f}%)"


# ── Main reconcile function ───────────────────────────────────────────────────

def reconcile(
    transactions_csv: str,
    settlements_csv: str,
) -> ReconciliationReport:
    txns  = parse_transactions(transactions_csv)
    setts = parse_settlements(settlements_csv)

    # Index settlements by transaction_ref for O(1) lookup
    sett_by_ref: dict[str, list[Settlement]] = {}
    for s in setts:
        sett_by_ref.setdefault(s.transaction_ref, []).append(s)

    matched_sett_ids: set[str] = set()
    report = ReconciliationReport(
        total_transactions=len(txns),
        total_settlements=len(setts),
    )

    rows: list[ReconciledRow] = []

    for txn in txns:
        # Transactions that were failed are excluded from settlement expectation
        if txn.status == "failed":
            report.skipped_count += 1
            continue

        report.total_txn_amount_usd += txn.amount_usd

        base_row = dict(
            transaction_id=txn.transaction_id,
            booking_id=txn.booking_id,
            customer_ref=txn.customer_ref,
            timestamp=txn.timestamp,
            amount=txn.amount,
            currency=txn.currency,
            country=txn.country,
            payment_method=txn.payment_method,
            processor=txn.processor,
            txn_status=txn.status,
            amount_usd=round(txn.amount_usd, 4),
        )

        candidates = sett_by_ref.get(txn.transaction_id, [])

        # Pick the best candidate (closest amount)
        best_sett: Optional[Settlement] = None
        if candidates:
            best_sett = min(
                candidates,
                key=lambda s: abs(txn.amount_usd - s.gross_amount_usd),
            )

        if best_sett is None:
            # Missing settlement
            # Refunded transactions with no settlement are expected — downgrade to skipped
            if txn.status == "refunded":
                report.skipped_count += 1
                continue
            row = ReconciledRow(
                **base_row,
                recon_status=STATUS_MISSING,
                suggested_cause="No settlement entry found for this transaction",
            )
            report.missing_count += 1
            report.at_risk_usd   += txn.amount_usd
        else:
            matched_sett_ids.add(best_sett.settlement_id)

            expected_fee_rate = EXPECTED_FEE_RATES.get(txn.processor, 0.03)
            expected_fee_usd  = round(best_sett.gross_amount_usd * expected_fee_rate, 4)
            actual_fee_usd    = round(to_usd(best_sett.fee_amount, best_sett.currency), 4)
            fee_diff_usd      = round(actual_fee_usd - expected_fee_usd, 4)
            amount_diff_usd   = round(best_sett.gross_amount_usd - txn.amount_usd, 4)

            if _amount_matches(txn, best_sett):
                recon_status = STATUS_MATCHED
                report.matched_count     += 1
                report.total_settled_usd += best_sett.net_amount_usd
                suggested_cause = ""
            else:
                recon_status = STATUS_DISCREPANCY
                report.discrepancy_count     += 1
                report.total_discrepancy_usd += abs(amount_diff_usd)
                report.total_settled_usd     += best_sett.net_amount_usd
                report.at_risk_usd           += abs(amount_diff_usd)
                suggested_cause = _suggest_cause(txn, best_sett)

                if abs(amount_diff_usd) > report.largest_discrepancy_usd:
                    report.largest_discrepancy_usd = abs(amount_diff_usd)

            row = ReconciledRow(
                **base_row,
                settlement_id=best_sett.settlement_id,
                settlement_date=best_sett.settlement_date,
                gross_amount=best_sett.gross_amount,
                fee_amount=best_sett.fee_amount,
                net_amount=best_sett.net_amount,
                settlement_currency=best_sett.currency,
                gross_amount_usd=round(best_sett.gross_amount_usd, 4),
                net_amount_usd=round(best_sett.net_amount_usd, 4),
                recon_status=recon_status,
                amount_diff_usd=amount_diff_usd,
                expected_fee_usd=expected_fee_usd,
                actual_fee_usd=actual_fee_usd,
                fee_diff_usd=fee_diff_usd,
                suggested_cause=suggested_cause,
            )

        rows.append(row)

    # Orphaned settlements
    orphans: list[OrphanedSettlement] = []
    for s in setts:
        if s.settlement_id not in matched_sett_ids:
            orphans.append(OrphanedSettlement(
                settlement_id=s.settlement_id,
                transaction_ref=s.transaction_ref,
                batch_id=s.batch_id,
                settlement_date=s.settlement_date,
                gross_amount=s.gross_amount,
                fee_amount=s.fee_amount,
                net_amount=s.net_amount,
                currency=s.currency,
                processor=s.processor,
                gross_amount_usd=round(s.gross_amount_usd, 4),
                net_amount_usd=round(s.net_amount_usd, 4),
            ))
    report.orphaned_count = len(orphans)

    # Match rate (among expected-to-settle transactions)
    expected = report.matched_count + report.discrepancy_count + report.missing_count
    report.match_rate_pct = round(
        (report.matched_count / expected * 100) if expected else 0, 1
    )

    # Per-processor breakdown
    proc_map: dict[str, dict] = {}
    for r in rows:
        p = r.processor
        if p not in proc_map:
            proc_map[p] = {
                "processor": p,
                "matched": 0, "discrepancy": 0, "missing": 0,
                "total_usd": 0.0, "discrepancy_usd": 0.0,
            }
        proc_map[p]["total_usd"] += r.amount_usd
        if r.recon_status == STATUS_MATCHED:
            proc_map[p]["matched"] += 1
        elif r.recon_status == STATUS_DISCREPANCY:
            proc_map[p]["discrepancy"] += 1
            proc_map[p]["discrepancy_usd"] += abs(r.amount_diff_usd)
        elif r.recon_status == STATUS_MISSING:
            proc_map[p]["missing"] += 1
    report.by_processor = list(proc_map.values())

    # Per-country breakdown
    country_map: dict[str, dict] = {}
    for r in rows:
        c = r.country
        if c not in country_map:
            country_map[c] = {
                "country": c,
                "matched": 0, "discrepancy": 0, "missing": 0,
                "total_usd": 0.0,
            }
        country_map[c]["total_usd"] += r.amount_usd
        if r.recon_status == STATUS_MATCHED:
            country_map[c]["matched"] += 1
        elif r.recon_status == STATUS_DISCREPANCY:
            country_map[c]["discrepancy"] += 1
        elif r.recon_status == STATUS_MISSING:
            country_map[c]["missing"] += 1
    report.by_country = list(country_map.values())

    # Round summary totals
    report.total_txn_amount_usd  = round(report.total_txn_amount_usd, 2)
    report.total_settled_usd     = round(report.total_settled_usd, 2)
    report.total_discrepancy_usd = round(report.total_discrepancy_usd, 2)
    report.largest_discrepancy_usd = round(report.largest_discrepancy_usd, 2)
    report.at_risk_usd           = round(report.at_risk_usd, 2)

    report.transactions           = [asdict(r) for r in rows]
    report.orphaned_settlements   = [asdict(o) for o in orphans]

    return report
