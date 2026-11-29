"""
Generates a bank statement, a ledger (cash book) export and an answer key for testing ReconX.

    python test_data/generate_test_files.py

Writes, next to this script:
  bank_statement_nov2026.csv   HDFC-style statement: DD/MM/YYYY dates, Withdrawal/Deposit columns,
                               Indian digit grouping, running balance
  ledger_cashbook_nov2026.csv  Tally-style bank book: DD-Mon-YYYY dates, voucher numbers,
                               Payment/Receipt columns
  expected_results.csv         Answer key: one line per case with the status ReconX should show

All names and numbers are fictional. Output is deterministic (fixed random seed).
"""
import csv
import os
import random
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
rng = random.Random(2026)

PARTIES = [
    'Kaveri Traders', 'Lotus Packaging Pvt Ltd', 'Sahyadri Logistics', 'Gupta & Sons', 'Meridian Software Services',
    'Aarav Textiles', 'Nilgiri Foods', 'Pune Office Supplies', 'BlueRiver Consultants', 'Ganesh Electricals',
    'Deccan Courier Services', 'Shree Balaji Hardware', 'Vistara Events', 'Orchid Healthcare Supplies',
]
START = date(2026, 11, 2)

bank, ledger, key = [], [], []
_ref_seq = [100000]


def new_ref(prefix='UTIB'):
    _ref_seq[0] += rng.randint(11, 97)
    return f"{prefix}N2026{_ref_seq[0]:08d}"


def amount(lo=5_000, hi=4_00_000):
    return round(rng.uniform(lo, hi), 2)


def add_bank(d, ref, amt, direction, party, narration):
    bank.append({'date': d, 'ref': ref, 'amount': amt, 'direction': direction, 'party': party, 'narration': narration})
    return bank[-1]


def add_ledger(d, ref, amt, direction, party, narration):
    ledger.append({'date': d, 'ref': ref, 'amount': amt, 'direction': direction, 'party': party, 'narration': narration})
    return ledger[-1]


def case(scenario, bank_rows, ledger_rows, status, tests, bank_status=None, ledger_status=None):
    key.append({'scenario': scenario, 'bank_rows': bank_rows, 'ledger_rows': ledger_rows,
                'bank_status': bank_status or status, 'ledger_status': ledger_status or status, 'tests': tests})


def day(i):
    return START + timedelta(days=i % 26)


# 1. Exact matches: same date, reference and amount
for i in range(30):
    d, ref, amt, party = day(i), new_ref(), amount(), rng.choice(PARTIES)
    direction = rng.choice(['Debit', 'Credit'])
    kind = 'Payment to' if direction == 'Debit' else 'Receipt from'
    b = add_bank(d, ref, amt, direction, party, f"NEFT {kind} {party}")
    l = add_ledger(d, ref, amt, direction, party, f"{kind} {party}")
    case('Exact match', [b], [l], 'Matched', 'Same date, reference and amount')

# 2. Timing differences: bank posts 1-3 days after the books
for lag in (1, 1, 2, 2, 3):
    d, ref, amt, party = day(rng.randint(0, 20)), new_ref(), amount(), rng.choice(PARTIES)
    b = add_bank(d + timedelta(days=lag), ref, amt, 'Credit', party, f"NEFT Receipt from {party}")
    l = add_ledger(d, ref, amt, 'Credit', party, f"Receipt from {party}")
    case('Timing difference', [b], [l], 'Matched', f"Bank posts {lag} day(s) after the ledger: still a match")

# 3. Paise rounding (difference of ₹1 or less)
for diff in (0.25, 0.60, 0.90):
    d, ref, amt, party = day(rng.randint(0, 25)), new_ref(), amount(), rng.choice(PARTIES)
    b = add_bank(d, ref, amt, 'Debit', party, f"RTGS Payment to {party}")
    l = add_ledger(d, ref, round(amt + diff, 2), 'Debit', party, f"Payment to {party}")
    case('Rounding difference', [b], [l], 'Matched', f"Amounts differ by Rs {diff:.2f} (rounding, within Rs 1 tolerance)")

# 4. Reference format difference (bank drops a letter from the UTR prefix)
for _ in range(3):
    d, amt, party = day(rng.randint(0, 25)), amount(), rng.choice(PARTIES)
    digits = f"{rng.randint(10**11, 10**12 - 1)}"
    b = add_bank(d, f"HDFC{digits}", amt, 'Credit', party, f"IMPS Receipt from {party}")
    l = add_ledger(d, f"HDFCR{digits}", amt, 'Credit', party, f"Receipt from {party}")
    case('Reference format difference', [b], [l], 'Matched', 'UTR prefix HDFCR in books vs HDFC at the bank, same number')

# 5. Bank fee / TDS deducted: bank receives less than invoiced
for fee in (118.00, 236.00, 590.00, 1180.00):
    d, ref, amt, party = day(rng.randint(0, 25)), new_ref(), amount(50_000, 4_00_000), rng.choice(PARTIES)
    b = add_bank(d, ref, round(amt - fee, 2), 'Credit', party, f"NEFT Receipt from {party} (net of charges)")
    l = add_ledger(d, ref, amt, 'Credit', party, f"Receipt from {party} against invoice")
    case('Amount mismatch (fee/TDS)', [b], [l], 'Amount Mismatch', f"Bank credit is Rs {fee:,.2f} short: fee or TDS not booked")

# 6. Same reference but dates too far apart
for gap in (5, 6, 7):
    d, ref, amt, party = day(rng.randint(0, 15)), new_ref(), amount(), rng.choice(PARTIES)
    b = add_bank(d + timedelta(days=gap), ref, amt, 'Debit', party, f"NEFT Payment to {party}")
    l = add_ledger(d, ref, amt, 'Debit', party, f"Payment to {party}")
    case('Date mismatch', [b], [l], 'Date Mismatch', f"Same reference and amount, {gap} days apart (beyond the 3-day tolerance)")

# 7. Booked in the wrong direction (receipt entered as payment)
for _ in range(2):
    d, ref, amt, party = day(rng.randint(0, 25)), new_ref(), amount(), rng.choice(PARTIES)
    b = add_bank(d, ref, amt, 'Credit', party, f"NEFT Receipt from {party}")
    l = add_ledger(d, ref, amt, 'Debit', party, f"Payment to {party} (posted on the wrong side)")
    case('Debit/Credit reversed', [b], [l], 'Direction Mismatch', 'Bank shows money in, books show money out')

# 8. Bank posted the same transaction twice
for _ in range(2):
    d, ref, amt, party = day(rng.randint(0, 25)), new_ref(), amount(5_000, 50_000), rng.choice(PARTIES)
    original = add_bank(d, ref, amt, 'Debit', party, f"NEFT Payment to {party}")
    copy = add_bank(d, ref, amt, 'Debit', party, f"NEFT Payment to {party}")
    l = add_ledger(d, ref, amt, 'Debit', party, f"Payment to {party}")
    case('Duplicate bank posting', [original], [l], 'Possible Duplicate',
         'Original entry and its ledger match are held until the duplicate is resolved')
    case('Duplicate bank posting', [copy], [], 'Duplicate', 'Second posting of the same reference, amount and date')

# 9. One ledger entry settled by two bank entries
for party, total, parts in (('Sahyadri Logistics', 4_53_266.00, (2_71_959.60, 1_81_306.40)),
                            ('Orchid Healthcare Supplies', 8_44_151.00, (5_06_490.60, 3_37_660.40))):
    d = day(rng.randint(3, 20))
    direction = 'Credit' if party == 'Sahyadri Logistics' else 'Debit'
    kind = 'Receipt from' if direction == 'Credit' else 'Payment to'
    l = add_ledger(d, f"INV/2026/{rng.randint(1000, 1999)}", total, direction, party, f"{kind} {party} (single invoice)")
    bs = [add_bank(d + timedelta(days=j), new_ref(), p, direction, party, f"NEFT {kind} {party} part {j + 1}")
          for j, p in enumerate(parts)]
    case('Split settlement', bs, [l], 'Split Match',
         f"Ledger Rs {total:,.2f} = bank " + ' + '.join(f"Rs {p:,.2f}" for p in parts))

# 10. In the bank statement only (not yet booked)
for narration, party, amt, direction in (('Bank charges - NEFT/RTGS', 'HDFC Bank', 590.00, 'Debit'),
                                         ('GST on bank charges', 'HDFC Bank', 106.20, 'Debit'),
                                         ('Interest on savings', 'HDFC Bank', 1245.50, 'Credit'),
                                         ('NEFT receipt - remitter not identified', '', 18500.00, 'Credit')):
    b = add_bank(day(rng.randint(5, 25)), new_ref('HDFC'), amt, direction, party, narration)
    case('Bank only', [b], [], 'Unmatched', f"{narration}: needs to be booked in the ledger")

# 11. In the books only (not yet through the bank)
for narration, party, amt, direction in (('Cheque issued, not yet presented', 'Ganesh Electricals', 42_300.00, 'Debit'),
                                         ('Cheque issued, not yet presented', 'Vistara Events', 1_15_000.00, 'Debit'),
                                         ('Cash deposited, in transit', 'Cash', 25_000.00, 'Credit'),
                                         ('NEFT payment initiated on 30-Nov', 'Deccan Courier Services', 8_850.00, 'Debit')):
    l = add_ledger(date(2026, 11, 28 + rng.randint(0, 2)), f"CHQ{rng.randint(100000, 999999)}", amt, direction, party, narration)
    case('Ledger only', [], [l], 'Unmatched', f"{narration}: timing item, will clear next month")


# ---- assign IDs in date order and write the files --------------------------------------
def inr(x):
    """Indian digit grouping: 453266.0 -> '4,53,266.00'"""
    whole, frac = f"{x:.2f}".split('.')
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ','.join(groups + [tail])
    return f"{whole}.{frac}"


bank.sort(key=lambda r: (r['date'], r['ref']))
for i, r in enumerate(bank, start=1):
    r['id'] = f"BK{i:04d}"
ledger.sort(key=lambda r: (r['date'], r['ref']))
for i, r in enumerate(ledger, start=1):
    r['id'] = f"VCH-{i:04d}"

balance = 25_00_000.00
with open(os.path.join(HERE, 'bank_statement_nov2026.csv'), 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['Txn ID', 'Date', 'Narration', 'Chq./Ref.No.', 'Withdrawal Amt.', 'Deposit Amt.', 'Closing Balance', 'Party'])
    for r in bank:
        balance += r['amount'] if r['direction'] == 'Credit' else -r['amount']
        w.writerow([r['id'], r['date'].strftime('%d/%m/%Y'), r['narration'], r['ref'],
                    inr(r['amount']) if r['direction'] == 'Debit' else '',
                    inr(r['amount']) if r['direction'] == 'Credit' else '',
                    inr(balance), r['party']])

with open(os.path.join(HERE, 'ledger_cashbook_nov2026.csv'), 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['Vch No.', 'Date', 'Party Name', 'Ref No.', 'Narration', 'Payment', 'Receipt'])
    for r in ledger:
        w.writerow([r['id'], r['date'].strftime('%d-%b-%Y'), r['party'], r['ref'], r['narration'],
                    f"{r['amount']:.2f}" if r['direction'] == 'Debit' else '',
                    f"{r['amount']:.2f}" if r['direction'] == 'Credit' else ''])

with open(os.path.join(HERE, 'expected_results.csv'), 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['case_no', 'scenario', 'bank_txn_ids', 'ledger_vch_nos', 'expected_bank_status', 'expected_ledger_status', 'what_it_tests'])
    for i, c in enumerate(key, start=1):
        w.writerow([i, c['scenario'], ';'.join(r['id'] for r in c['bank_rows']), ';'.join(r['id'] for r in c['ledger_rows']),
                    c['bank_status'] if c['bank_rows'] else '', c['ledger_status'] if c['ledger_rows'] else '', c['tests']])

print(f"bank rows: {len(bank)}, ledger rows: {len(ledger)}, cases: {len(key)}")
