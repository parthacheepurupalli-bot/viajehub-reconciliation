"""
generate_data.py
Generates realistic sample transaction and settlement CSVs for ViajeHub demo.

Usage:
    python generate_data.py
Outputs:
    sample_data/transactions.csv
    sample_data/settlements.csv
"""

import csv
import random
import uuid
from datetime import datetime, timedelta
from pathlib import Path

random.seed(42)

# ── Config ────────────────────────────────────────────────────────────────────

COUNTRIES = ["MX", "BR", "CO", "AR", "CL", "PE", "UY"]

COUNTRY_CONFIG = {
    "MX": {"currency": "MXN", "methods": ["OXXO", "credit_card", "debit_card"], "processor": "Stripe"},
    "BR": {"currency": "BRL", "methods": ["PIX", "Boleto", "credit_card"],       "processor": "MercadoPago"},
    "CO": {"currency": "COP", "methods": ["PSE", "credit_card", "Nequi"],         "processor": "PayU"},
    "AR": {"currency": "ARS", "methods": ["Rapipago", "credit_card", "MP_wallet"],"processor": "MercadoPago"},
    "CL": {"currency": "CLP", "methods": ["Webpay", "credit_card", "Khipu"],      "processor": "Kushki"},
    "PE": {"currency": "PEN", "methods": ["PagoEfectivo", "credit_card", "Yape"], "processor": "Kushki"},
    "UY": {"currency": "UYU", "methods": ["RedPagos", "credit_card", "OCA"],      "processor": "PayPal"},
}

# Approximate USD exchange rates
FX_TO_USD = {
    "MXN": 1 / 17.5,
    "BRL": 1 / 5.0,
    "COP": 1 / 4000.0,
    "ARS": 1 / 1000.0,
    "CLP": 1 / 900.0,
    "PEN": 1 / 3.8,
    "UYU": 1 / 40.0,
    "USD": 1.0,
}

# Processor fee rates
PROCESSOR_FEES = {
    "Stripe":      0.029,
    "MercadoPago": 0.032,
    "PayU":        0.028,
    "Kushki":      0.031,
    "PayPal":      0.034,
}

NUM_TRANSACTIONS = 200
START_DATE = datetime(2025, 1, 1)
END_DATE   = datetime(2025, 1, 31)


def rand_date(start, end):
    delta = end - start
    return start + timedelta(seconds=random.randint(0, int(delta.total_seconds())))


def rand_amount(currency):
    """Return a realistic booking amount in the given currency."""
    usd_amount = random.uniform(50, 1200)          # typical travel booking
    local_amount = usd_amount / FX_TO_USD[currency]
    return round(local_amount, 2)


# ── Generate Transactions ─────────────────────────────────────────────────────

transactions = []
for i in range(NUM_TRANSACTIONS):
    country = random.choice(COUNTRIES)
    cfg     = COUNTRY_CONFIG[country]
    currency = cfg["currency"]
    amount   = rand_amount(currency)
    ts       = rand_date(START_DATE, END_DATE)
    status   = random.choices(
        ["completed", "completed", "completed", "completed", "refunded", "failed"],
        weights=[60, 60, 60, 60, 10, 5],
    )[0]

    transactions.append({
        "transaction_id":  f"TXN-{str(uuid.uuid4())[:8].upper()}",
        "booking_id":      f"BK-{random.randint(100000, 999999)}",
        "customer_ref":    f"CUST-{random.randint(1000, 9999)}",
        "timestamp":       ts.strftime("%Y-%m-%d %H:%M:%S"),
        "amount":          amount,
        "currency":        currency,
        "country":         country,
        "payment_method":  random.choice(cfg["methods"]),
        "processor":       cfg["processor"],
        "status":          status,
    })

# Sort by timestamp for realism
transactions.sort(key=lambda x: x["timestamp"])


# ── Build Settlements ─────────────────────────────────────────────────────────

# Only completed transactions are eligible for settlement
completed = [t for t in transactions if t["status"] == "completed"]
refunded  = [t for t in transactions if t["status"] == "refunded"]

# Shuffle so our "missing" selection is random
eligible = completed[:]
random.shuffle(eligible)

# Split into groups
n_clean       = int(len(eligible) * 0.75)   # ~75% clean match
n_discrepancy = int(len(eligible) * 0.10)   # ~10% amount mismatch
n_missing     = len(eligible) - n_clean - n_discrepancy  # rest: no settlement

clean_txns       = eligible[:n_clean]
discrepancy_txns = eligible[n_clean: n_clean + n_discrepancy]
# missing_txns   = eligible[n_clean + n_discrepancy:]   # intentionally unsettled

settlements = []

DISCREPANCY_CAUSES = [
    ("currency_conversion_fee",  0.015),   # extra 1.5% currency fee
    ("higher_fee_rate",          0.008),   # processor charged 0.8% more
    ("lower_fee_rate",          -0.006),   # processor charged 0.6% less
    ("partial_settlement",      -0.05),    # only 95% settled
    ("chargeback_deduction",    -0.10),    # 10% chargeback
    ("rounding_error",           0.001),   # tiny rounding
]


def make_settlement(txn, amount_delta_pct=0.0, cause=""):
    processor = txn["processor"]
    fee_rate  = PROCESSOR_FEES[processor]
    gross     = txn["amount"] * (1 + amount_delta_pct)
    fee       = round(gross * fee_rate, 2)
    net       = round(gross - fee, 2)
    settle_date = (
        datetime.strptime(txn["timestamp"], "%Y-%m-%d %H:%M:%S")
        + timedelta(days=random.randint(1, 5))
    ).strftime("%Y-%m-%d")

    return {
        "settlement_id":    f"SET-{str(uuid.uuid4())[:8].upper()}",
        "transaction_ref":  txn["transaction_id"],
        "batch_id":         f"BATCH-{settle_date.replace('-', '')}",
        "settlement_date":  settle_date,
        "gross_amount":     round(gross, 2),
        "fee_amount":       fee,
        "net_amount":       net,
        "currency":         txn["currency"],
        "processor":        processor,
        "mismatch_cause":   cause,        # internal note — not in real data
    }


# 1. Clean matches
for txn in clean_txns:
    settlements.append(make_settlement(txn))

# 2. Discrepancy matches
for txn in discrepancy_txns:
    cause, delta = random.choice(DISCREPANCY_CAUSES)
    settlements.append(make_settlement(txn, amount_delta_pct=delta, cause=cause))

# 3. Orphaned settlements (no matching transaction — test/stale entries)
for _ in range(5):
    country  = random.choice(COUNTRIES)
    cfg      = COUNTRY_CONFIG[country]
    currency = cfg["currency"]
    gross    = rand_amount(currency)
    fee_rate = PROCESSOR_FEES[cfg["processor"]]
    fee      = round(gross * fee_rate, 2)
    net      = round(gross - fee, 2)
    settle_date = rand_date(START_DATE, END_DATE + timedelta(days=5)).strftime("%Y-%m-%d")

    settlements.append({
        "settlement_id":   f"SET-{str(uuid.uuid4())[:8].upper()}",
        "transaction_ref": f"TXN-GHOST-{random.randint(1000, 9999)}",  # no match
        "batch_id":        f"BATCH-{settle_date.replace('-', '')}",
        "settlement_date": settle_date,
        "gross_amount":    round(gross, 2),
        "fee_amount":      fee,
        "net_amount":      net,
        "currency":        currency,
        "processor":       cfg["processor"],
        "mismatch_cause":  "orphaned",
    })

# Shuffle settlements
random.shuffle(settlements)

# Remove internal mismatch_cause column from settlement CSV (real processors don't tell you)
settlement_export_keys = [
    "settlement_id", "transaction_ref", "batch_id", "settlement_date",
    "gross_amount", "fee_amount", "net_amount", "currency", "processor",
]

# ── Write CSVs ────────────────────────────────────────────────────────────────

out_dir = Path("sample_data")
out_dir.mkdir(exist_ok=True)

txn_path = out_dir / "transactions.csv"
with open(txn_path, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(transactions[0].keys()))
    w.writeheader()
    w.writerows(transactions)

set_path = out_dir / "settlements.csv"
with open(set_path, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=settlement_export_keys)
    w.writeheader()
    for s in settlements:
        w.writerow({k: s[k] for k in settlement_export_keys})

print(f"✅ Generated {len(transactions)} transactions → {txn_path}")
print(f"✅ Generated {len(settlements)} settlements  → {set_path}")
print()
print("Breakdown:")
print(f"  Completed transactions  : {len(completed)}")
print(f"  Refunded transactions   : {len(refunded)}")
print(f"  Failed transactions     : {len(transactions) - len(completed) - len(refunded)}")
print(f"  Clean settlements       : {len(clean_txns)}")
print(f"  Discrepancy settlements : {len(discrepancy_txns)}")
print(f"  Missing (no settlement) : {len(eligible) - len(clean_txns) - len(discrepancy_txns)}")
print(f"  Orphaned settlements    : 5")
