"""Reconcile completed pilot results and apply them to the next decision."""
from decimal import Decimal, InvalidOperation

from finance import decide

CASH_FIELDS = ('landed_spend', 'sales_revenue', 'delivery_spend', 'platform_fees',
               'refunds', 'setup_spend', 'ad_spend', 'receipts_collected')
COUNT_FIELDS = ('units_bought', 'units_sold', 'minimum_sales')


def reconcile(record, budget, inventory_limit, protected_cash):
    try:
        numbers = {key: Decimal(str(record[key])) for key in CASH_FIELDS + COUNT_FIELDS}
        if any(not value.is_finite() or value < 0 for value in numbers.values()):
            raise ValueError
        if any(numbers[key] != int(numbers[key]) for key in COUNT_FIELDS):
            raise ValueError
    except (KeyError, InvalidOperation, ValueError, TypeError) as error:
        raise ValueError('Enter nonnegative amounts and whole unit counts.') from error

    q, sold, target = (numbers[key] for key in COUNT_FIELDS)
    if not 1 <= q or sold > q or not 1 <= target <= q:
        raise ValueError('Require at least one purchased unit, sales within stock and a target within stock.')
    if record.get('source_type') not in ('Observed', 'Synthetic'):
        raise ValueError('Label the pilot as Observed or Synthetic.')
    if not str(record.get('reference', '')).strip():
        raise ValueError('Enter a pilot reference or a synthetic fixture label.')

    n = numbers
    if n['receipts_collected'] > n['sales_revenue'] or n['refunds'] > n['receipts_collected']:
        raise ValueError('Collected receipts cannot exceed sales revenue. Paid refunds cannot exceed collected receipts.')
    if sold == 0 and any(n[key] > 0 for key in ('sales_revenue', 'receipts_collected', 'refunds')):
        raise ValueError('A pilot with zero sales cannot record revenue, receipts or refunds.')

    cogs = n['landed_spend'] * sold / q
    expenses = sum(n[key] for key in ('delivery_spend', 'platform_fees', 'refunds', 'setup_spend', 'ad_spend'))
    required = n['landed_spend'] + expenses + Decimal(str(protected_cash))
    profit = n['sales_revenue'] - cogs - expenses
    collected_less_spend = n['receipts_collected'] - n['landed_spend'] - expenses
    checks = {
        'Pilot minimum sales': sold >= target,
        'Nonnegative accounting profit': profit >= 0,
        'Inventory spending within limit': n['landed_spend'] <= Decimal(str(inventory_limit)),
        'Cash requirement within budget': required <= Decimal(str(budget)),
    }
    return {
        'accounting_profit': float(round(profit, 2)),
        'cash_after_payments': float(round(Decimal(str(budget)) + collected_less_spend, 2)),
        'cash_recovered': collected_less_spend >= 0,
        'required_cash': float(round(required, 2)),
        'receivables': float(round(n['sales_revenue'] - n['receipts_collected'], 2)),
        'unsold_units': int(q - sold),
        'checks': checks,
    }


def recommend(offer, forecast, review_verified, demand_verified, confirmed, pilot=None):
    action, reason = decide(offer, forecast, review_verified, demand_verified, confirmed)
    if pilot and pilot['record']['source_type'] == 'Observed' and forecast['valid']:
        failed = [name for name, passed in pilot['outcome']['checks'].items() if not passed]
        if failed:
            return 'REVISE / STOP', 'Observed pilot missed these checks: ' + ', '.join(failed) + '. Review the pilot before repeating the order.'
    return action, reason
