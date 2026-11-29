# ReconX test files

Fictional November 2026 data (INR) for trying out and checking ReconX. All names and numbers are made up.

| File | What it is |
|---|---|
| `bank_statement_nov2026.csv` | Bank statement, HDFC-style: `DD/MM/YYYY` dates, Withdrawal / Deposit columns, Indian digit grouping, running balance. 62 rows. |
| `ledger_cashbook_nov2026.csv` | Books (Tally-style bank book): `DD-Mon-YYYY` dates, voucher numbers, Payment / Receipt columns. 58 rows. |
| `expected_results.csv` | Answer key: one line per case, with the status ReconX should show for each bank and ledger entry. 64 cases. |
| `generate_test_files.py` | Recreates the three files (`python test_data/generate_test_files.py`). |

## Cases covered

| Scenario | Cases | Expected status |
|---|---|---|
| Exact match | 30 | Matched |
| Timing difference (bank 1–3 days later) | 5 | Matched |
| Paise rounding (≤ ₹1) | 3 | Matched |
| Reference format difference (`HDFCR…` vs `HDFC…`) | 3 | Matched |
| Fee / TDS deducted by the bank | 4 | Amount Mismatch |
| Same reference, 5–7 days apart | 3 | Date Mismatch |
| Receipt booked as a payment | 2 | Direction Mismatch |
| Bank posted the same entry twice | 2 | Duplicate (copy) / Possible Duplicate (original + ledger) |
| One ledger entry = two bank entries | 2 | Split Match |
| Bank only (charges, GST, interest, unidentified receipt) | 4 | Unmatched |
| Ledger only (unpresented cheques, cash in transit, late NEFT) | 4 | Unmatched |

A correct run creates **19 exceptions**: 4 amount, 3 date, 2 direction, 2 duplicate, 8 missing.

## How to use

1. **Data Ingestion** → upload `bank_statement_nov2026.csv` → source **Bank Statement Feed** → columns are detected automatically → Import.
2. **Data Ingestion** → upload `ledger_cashbook_nov2026.csv` → source **ERP General Ledger** → Import.
3. **Reconciliation** → Bank Statement Feed vs ERP General Ledger → Run Reconciliation.
4. Compare the statuses on the **Transactions** page with `expected_results.csv`.

The automated version of this check is `tests/test_sample_files.py`.
