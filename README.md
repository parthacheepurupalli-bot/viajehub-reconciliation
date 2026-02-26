# ViajeHub Settlement Reconciliation Tool

🌐 **Live Demo: [viajehub-reconciliation-jfdlp93lg.vercel.app](https://viajehub-reconciliation-jfdlp93lg.vercel.app)**

A full-stack web application that helps ViajeHub's finance team reconcile processor settlement reports against their internal transaction database — surfacing mismatches, missing settlements, and orphaned entries in seconds.

---

## Screenshots

### Upload screen
![Upload screen](docs/screenshots/01_upload.png)

### Reconciliation dashboard
![Dashboard](docs/screenshots/02_dashboard.png)

### Transaction table (all statuses)
![Transaction table](docs/screenshots/03_table.png)

### Filtered to discrepancies only
![Discrepancies filter](docs/screenshots/04_discrepancies.png)

### Transaction detail modal with root-cause suggestion
![Detail modal](docs/screenshots/05_detail_modal.png)

---

## Quick Start

### 1. Install dependencies

```bash
cd backend
pip3 install -r requirements.txt
```

### 2. Start the server

```bash
cd backend
python3 -m uvicorn main:app --reload --port 8000
```

Open **http://localhost:8000** in your browser.

### 3. Upload the sample data

Click **"Load sample data"** in the UI — it auto-loads the bundled CSVs — then click **"Run Reconciliation"**.

Or upload the files manually:
- Transactions: `sample_data/transactions.csv`
- Settlements:  `sample_data/settlements.csv`

---

## Project Structure

```
viajehub-reconciliation/
├── generate_data.py            # Re-generate sample CSVs
├── sample_data/
│   ├── transactions.csv        # 200 internal transaction records
│   └── settlements.csv         # 161 processor settlement entries
└── backend/
    ├── main.py                 # FastAPI app + API routes
    ├── reconciler.py           # Matching engine (core logic)
    ├── currency.py             # FX rates (LATAM currencies → USD)
    ├── requirements.txt
    └── static/                 # Frontend (served by FastAPI)
        ├── index.html
        ├── style.css
        └── app.js
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET`  | `/api/health` | Health check |
| `POST` | `/api/reconcile` | Upload two CSVs, get full JSON report |
| `POST` | `/api/export-csv` | Upload two CSVs, download discrepancy CSV |
| `GET`  | `/docs` | Auto-generated Swagger UI |

### `POST /api/reconcile` — example response

```json
{
  "total_transactions": 200,
  "total_settlements":  161,
  "matched_count":      139,
  "discrepancy_count":   17,
  "missing_count":       28,
  "orphaned_count":       5,
  "match_rate_pct":    75.5,
  "total_txn_amount_usd":   125710.42,
  "total_settled_usd":       95929.47,
  "at_risk_usd":             19166.78,
  "by_processor": [...],
  "by_country":   [...],
  "transactions": [...],
  "orphaned_settlements": [...]
}
```

---

## CSV Schemas

### transactions.csv

| Column | Type | Description |
|--------|------|-------------|
| `transaction_id` | string | Unique ID (e.g. `TXN-A1B2C3D4`) |
| `booking_id` | string | Internal booking reference |
| `customer_ref` | string | Customer identifier |
| `timestamp` | datetime | `YYYY-MM-DD HH:MM:SS` |
| `amount` | float | Amount in local currency |
| `currency` | string | ISO code: `MXN`, `BRL`, `COP`, `ARS`, `CLP`, `PEN`, `UYU` |
| `country` | string | Two-letter country code |
| `payment_method` | string | `PIX`, `OXXO`, `PSE`, `credit_card`, etc. |
| `processor` | string | `Stripe`, `MercadoPago`, `PayU`, `Kushki`, `PayPal` |
| `status` | string | `completed`, `refunded`, `failed` |

### settlements.csv

| Column | Type | Description |
|--------|------|-------------|
| `settlement_id` | string | Processor-assigned settlement ID |
| `transaction_ref` | string | References `transaction_id` |
| `batch_id` | string | Batch/group identifier |
| `settlement_date` | date | `YYYY-MM-DD` |
| `gross_amount` | float | Amount before fees |
| `fee_amount` | float | Processor fee deducted |
| `net_amount` | float | Amount merchant receives |
| `currency` | string | ISO currency code |
| `processor` | string | Processor name |

---

## Matching Strategy

1. **Primary key match** — `settlement.transaction_ref == transaction.transaction_id` (exact string match, O(1) hash lookup)
2. **Best-candidate selection** — if multiple settlements reference the same transaction ID (e.g., a retry), the one with the smallest absolute USD difference is selected
3. **Amount tolerance** — `max($0.50, 0.5% of transaction amount in USD)` to absorb minor FX rounding
4. **Status rules** — `failed` and `refunded` transactions are excluded from the "expected to settle" pool; refunds are skipped rather than flagged missing

### Discrepancy Classification (`suggested_cause`)

| Scenario | Detection |
|----------|-----------|
| Higher fee rate | `actual_fee_rate > expected_fee_rate + 0.5%` |
| Lower fee rate | `actual_fee_rate < expected_fee_rate - 0.5%` |
| Partial settlement | Gross < 97% of transaction amount |
| FX surcharge | Gross 1–3% above transaction amount |
| Currency mismatch | settlement.currency ≠ transaction.currency |
| Rounding | USD difference < $0.05 |

---

## Sample Data Breakdown

| Category | Count |
|----------|-------|
| Total transactions | 200 |
| Completed | 184 |
| Refunded | 12 |
| Failed | 4 |
| Clean matches | 138 |
| Discrepancies | 18 |
| Missing settlements | 28 |
| Orphaned settlements | 5 |
| Total settlements | 161 |

---

## Tech Stack

- **Backend**: Python 3.9+, FastAPI, Uvicorn
- **Frontend**: Vanilla HTML/CSS/JavaScript (no build step), Chart.js
- **Data processing**: Pure Python stdlib (csv, io, dataclasses)

---

## Design Decisions & Assumptions

**Matching on transaction ID**: Real processors include a merchant transaction reference in their settlement reports. This is the most reliable join key — amount+date fuzzy matching is too ambiguous at scale.

**FX rates are static**: In production these would be fetched from an API (Open Exchange Rates, Fixer.io) at the settlement date. For this prototype, Jan 2025 mid-market rates are hardcoded in `currency.py`.

**Refunds excluded from missing**: A refunded transaction will not have a standard settlement entry; it may appear as a separate reversal line. Flagging all refunds as "missing" would produce false positives.

**Tolerance of 0.5%**: Currency conversion rounding can cause sub-cent differences. The 0.5% floor of $0.50 was chosen to avoid noise while still catching real fee discrepancies.

## What I'd Improve With More Time

1. **FX rate lookup by settlement date** — fetch historical rates from an API for accurate cross-currency reconciliation
2. **Bulk review actions** — "Mark all as reviewed", "Escalate to finance" with status persistence (SQLite or Postgres)
3. **Refund reconciliation** — match refund transactions to settlement reversal/chargeback lines
4. **Trend charts** — week-over-week discrepancy trend, match rate history
5. **Multi-file settlement upload** — one CSV per processor per batch, merged before reconciliation
6. **Authentication** — basic JWT auth before deployment to finance team
7. **Async processing** — for very large files (100k+ rows), run reconciliation as a background job with polling
