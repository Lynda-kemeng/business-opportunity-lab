"""Report 1 evaluation tools. Observations are supplied by the evaluator."""
from collections import defaultdict
from statistics import mean

from reviews import TOPICS
from simulator import simulate
from workflow import plan_check, SELLER_PROFILES


def review_scores(analysis, review_rows, labels):
    by_id = {row['review_id']: row['review'] for row in review_rows}
    expected, predicted = set(), set()
    for row in labels:
        review_id, topic = row.get('review_id'), row.get('topic')
        if review_id not in by_id or topic not in (*TOPICS, 'None'):
            raise ValueError('Labels must use loaded review IDs and the four report topics, or None.')
        if row.get('split') == 'held-out':
            expected.add((review_id, topic))
        elif row.get('split') != 'development':
            raise ValueError('Label split must be development or held-out.')
    held_out_ids = {review_id for review_id, _ in expected}
    if not held_out_ids:
        raise ValueError('Supply held-out labels before scoring.')
    for review_id, topic in expected:
        if topic == 'None' and any(rid == review_id and name != 'None' for rid, name in expected):
            raise ValueError('A None label cannot coexist with other labels for the same held-out review.')
    expected = {(review_id, topic) for review_id, topic in expected if topic != 'None'}
    exact_quotes, total_quotes = 0, 0
    for theme in analysis:
        for evidence in theme['evidence']:
            review_id = evidence['review_id']
            total_quotes += 1
            exact_quotes += by_id.get(review_id) == evidence['review']
            if review_id in held_out_ids:
                predicted.add((review_id, theme['topic']))
    correct = len(expected & predicted)
    return {
        'Held-out reviews': len(held_out_ids),
        'Topic precision': correct / len(predicted) if predicted else 0,
        'Topic recall': correct / len(expected) if expected else None,
        'Exact quote rate (all displayed evidence)': exact_quotes / total_quotes if total_quotes else None,
    }


def baseline_comparison(config, choices, seeds):
    expected = {(profile, method) for profile in ('200', '500', '1000')
                for method in ('App', 'LLM + spreadsheet')}
    seeds = tuple(seeds)
    if not seeds:
        raise ValueError('Provide at least one simulation seed.')
    seen = set()
    for row in choices:
        key = row.get('profile'), row.get('method')
        if key not in expected or key in seen or row.get('choice') not in ('A', 'B', 'C', 'Reject'):
            raise ValueError('Provide one A, B, C or Reject decision per profile and method.')
        seen.add(key)
    if seen != expected:
        raise ValueError('The comparison requires both methods for all three seller profiles.')

    rows = []
    for profile, limits in zip(('200', '500', '1000'), SELLER_PROFILES.values()):
        budget, inventory_limit, protected_cash = limits
        market = dict(config, budget=budget, inventory_limit=inventory_limit, protected_cash=protected_cash)
        offers = {offer['id']: offer for offer in market['products']}
        available = [key for key, item in offers.items() if plan_check(item, market)['valid']]
        for row in choices:
            if row['profile'] != profile:
                continue
            choice = row['choice']
            order = choice != 'Reject'
            check = plan_check(offers[choice], market) if order else None
            runs = [simulate(market, seed, choice)['summary'][0] for seed in seeds] if order and check['complete'] else []
            cash_errors = {'Available cash', 'Inventory limit'}
            rows.append({
                'profile': profile,
                'method': row['method'],
                'choice': choice,
                'cash_limit_error': bool(order and cash_errors.intersection(check['errors'])),
                'invalid_order': bool(order and not check['valid']),
                'rejected_opportunity': bool(not order and available),
                'mean_simulated_profit': round(mean(run['profit'] for run in runs), 2) if runs else None,
                'mean_unsold_units': round(mean(run['remaining'] for run in runs), 2) if runs else None,
                'runs': len(runs),
            })
    return rows


def usability_summary(rows):
    if not 6 <= len(rows) <= 8:
        raise ValueError('Supply results for 6 to 8 participants.')
    grouped = defaultdict(list)
    seen = set()
    for row in rows:
        participant = (row.get('participant_id') or '').strip()
        if not participant or participant in seen or row.get('source_type') not in ('Observed', 'Synthetic'):
            raise ValueError('Use unique anonymous participant IDs and label each row Observed or Synthetic.')
        seen.add(participant)
        try:
            time = float(row['seconds'])
            errors = int(row['critical_errors'])
            flags = [row[key] for key in ('completed', 'explained', 'revised_after_moq')]
            if not 0 < time < float('inf') or errors < 0 or any(flag not in ('0', '1') for flag in flags):
                raise ValueError
        except (KeyError, ValueError, TypeError) as error:
            raise ValueError('Use positive seconds, nonnegative error counts and 0/1 outcome fields.') from error
        grouped[row['source_type']].append((time, errors, *(int(flag) for flag in flags)))
    return [
        {'source_type': source, 'participants': len(values), 'mean_seconds': round(mean(v[0] for v in values), 2),
         'critical_errors': sum(v[1] for v in values), 'completion_rate': mean(v[2] for v in values),
         'explained_rate': mean(v[3] for v in values), 'revised_after_moq_rate': mean(v[4] for v in values)}
        for source, values in grouped.items()
    ]
