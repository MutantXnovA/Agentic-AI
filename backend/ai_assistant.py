import random
from config import Config, format_inr
from difflib import SequenceMatcher

def analyze_exception_root_cause(exc_type: str, description: str, amount: float, source_a_desc: str = None, source_b_desc: str = None) -> dict:
    """
    Suggested root cause and resolution for an exception, chosen by exception type.
    Non-binding guidance for analysts.
    """
    suggestions = {
        'Missing Transaction': {
            'probable_root_cause': 'Timing lag between banking gateway settlement cycles and internal ledger post date OR unposted bank transfer.',
            'suggested_resolution': 'Request bank transaction receipt. If confirmed, initiate manual posting or wait for next clearing batch.'
        },
        'Amount Mismatch': {
            'probable_root_cause': 'Uncaptured bank processing fee, FX spread deduction, or tax withholding (TDS / VAT deduction at source).',
            'suggested_resolution': 'Verify fee schedule. Post fee adjustment entry of exact difference amount to Bank Charges Ledger.'
        },
        'Duplicate Transaction': {
            'probable_root_cause': 'Double submission by payment gateway webhook retry or duplicate file import.',
            'suggested_resolution': 'Flag transaction as duplicate, request gateway confirmation, and process reversal/void entry.'
        },
        'Date Mismatch': {
            'probable_root_cause': 'Weekend / public holiday clearing delay or value-date posting convention difference.',
            'suggested_resolution': 'Approve date tolerance exception. No ledger monetary adjustment required.'
        },
        'Currency Mismatch': {
            'probable_root_cause': 'Multi-currency conversion missing FX rate conversion entry in accounting ledger.',
            'suggested_resolution': 'Apply spot exchange rate for transaction date and post realized FX gain/loss difference.'
        },
        'Debit/Credit Mismatch': {
            'probable_root_cause': 'Same reference and amount booked in opposite directions: a reversal/refund, or an entry posted to the wrong side in the ledger.',
            'suggested_resolution': 'Check whether one side is a reversal of the other. If the ledger direction is wrong, pass a correcting journal for twice the amount; if it is a genuine reversal, match it to the original entry.'
        },
        'Failed Payment': {
            'probable_root_cause': 'Insufficient funds, invalid account number, or bank network failure.',
            'suggested_resolution': 'Contact counterparty to re-initiate payment or trigger automated retry workflow.'
        }
    }
    
    default_resp = {
        'probable_root_cause': 'Operational discrepancy requiring manual ledger verification against source statement.',
        'suggested_resolution': 'Compare transaction references with bank deposit slips and post corrective ledger journal entry.'
    }
    
    # Standard guidance looked up by exception type; there is no model or probability behind it,
    # so no confidence score is reported.
    result = dict(suggestions.get(exc_type, default_resp))
    result['basis'] = f"Standard guidance for {exc_type} exceptions" if exc_type in suggestions else 'General guidance'
    result['is_suggestion'] = True
    return result

def detect_anomalies(transactions: list) -> list:
    """
    Identifies unusual transactions (e.g. unusually round amounts, extreme outliers, duplicate references).
    """
    anomalies = []
    seen_refs = {}
    for t in transactions:
        try:
            amount = float(t.get('amount', 0))
        except (ValueError, TypeError):
            amount = 0.0
            
        ext_id = t.get('external_txn_id', '')
        ref = t.get('ref_number', '')
        t_id = t.get('id')
        
        # 1. Large round numbers
        if amount >= Config.ANOMALY_ROUND_AMOUNT_MIN and (amount % 1000 == 0 or amount % 500 == 0):
            anomalies.append({
                'txn_id': t_id,
                'external_txn_id': ext_id,
                'anomaly_type': 'Unusual Round High Value',
                'severity': 'High' if amount >= Config.ANOMALY_ROUND_AMOUNT_HIGH else 'Medium',
                'reason': f"Transaction amount {format_inr(amount)} is an exact multiple of 500/1,000 at or above the {format_inr(Config.ANOMALY_ROUND_AMOUNT_MIN)} threshold."
            })
            
        # 2. Outlier extreme high amounts
        if amount >= Config.ANOMALY_OUTLIER_MIN:
            anomalies.append({
                'txn_id': t_id,
                'external_txn_id': ext_id,
                'anomaly_type': 'High Value Outlier',
                'severity': 'Critical',
                'reason': f"Transaction amount {format_inr(amount)} is at or above the high-value risk threshold of {format_inr(Config.ANOMALY_OUTLIER_MIN)}."
            })
            
        # 3. Duplicate references across distinct transaction IDs
        if ref and ref != 'N/A':
            if ref in seen_refs:
                prev_t = seen_refs[ref]
                if prev_t.get('external_txn_id') != ext_id:
                    anomalies.append({
                        'txn_id': t_id,
                        'external_txn_id': ext_id,
                        'anomaly_type': 'Duplicate Reference',
                        'severity': 'High',
                        'reason': f"Reference {ref} is reused by both {ext_id} and {prev_t.get('external_txn_id')}."
                    })
            else:
                seen_refs[ref] = t
                
    return anomalies
