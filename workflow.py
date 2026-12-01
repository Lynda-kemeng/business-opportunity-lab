"""Validation for saved inputs and imported supplier quote packages."""
import copy

from finance import MONEY_FIELDS, calculate

SELLER_PROFILES = {
    '$200 · Cash-constrained': (200, 50, 60),
    '$500 · Report example': (500, 100, 150),
    '$1,000 · Larger test budget': (1000, 250, 250),
}
SOURCE_TYPES = ('Observed', 'Assumed', 'Synthetic')
QUOTE_TYPES = ('Assumed', 'Unverified', 'Verified')


def import_offers(config, package):
    if not isinstance(package, dict) or not isinstance(package.get('products'), list):
        raise ValueError('Use the downloadable offer JSON format with a products array.')
    updates = package['products']
    if len(updates) != 3 or any(not isinstance(item, dict) for item in updates):
        raise ValueError('Provide exactly three offer objects, one each for A, B and C.')
    ids = [item.get('id') for item in updates]
    if sorted(str(item) for item in ids) != list('ABC'):
        raise ValueError('Offer IDs must be A, B and C, once each.')

    safe_config = copy.deepcopy(config)
    by_id = {item['id']: item for item in updates}
    for existing in safe_config['products']:
        item = by_id[existing['id']]
        for field in (*MONEY_FIELDS, 'quantity', 'moq'):
            value = item.get(field)
            if value is not None and (type(value) not in (int, float) or not 0 <= value <= 1_000_000_000):
                raise ValueError(f'{item["id"]} has an invalid {field}. Use a nonnegative number or null.')
            if value is not None and field in ('quantity', 'moq') and (value < 1 or int(value) != value):
                raise ValueError(f'{item["id"]} needs a positive whole number for {field}.')
            existing[field] = value
        for field in ('dimensions', 'features', 'source'):
            if field in item:
                if not isinstance(item[field], str):
                    raise ValueError(f'{field} must be text.')
                existing[field] = item[field]
        source_type = item.get('source_type', 'Assumed')
        if source_type not in SOURCE_TYPES or type(item.get('in_stock')) is not bool:
            raise ValueError('Label each imported offer and set in_stock to true or false.')
        existing['source_type'] = source_type
        existing['in_stock'] = item['in_stock']
        existing['quote_status'] = 'Assumed' if source_type == 'Assumed' else 'Unverified'
        existing['fit_status'] = 'Unverified'
    return safe_config


def import_listings(rows):
    if not 6 <= len(rows) <= 10:
        raise ValueError('Provide 6 to 10 comparable listings.')
    ids = set()
    products = set()
    for row in rows:
        for field in ('listing_id', 'product', 'price', 'dimensions', 'moq', 'delivery_terms',
                      'source_type', 'reference'):
            if not str(row.get(field) or '').strip():
                raise ValueError(f'Missing listing field: {field}.')
        if row['listing_id'] in ids or row['product'] not in 'ABC' or len(row['product']) != 1:
            raise ValueError('Use unique listing IDs and product letters A, B or C.')
        ids.add(row['listing_id'])
        products.add(row['product'])
        if row['source_type'] not in SOURCE_TYPES:
            raise ValueError('Listing source_type must be Observed, Assumed or Synthetic.')
        try:
            price, moq = float(row['price']), int(row['moq'])
            if not 0 <= price < float('inf') or moq < 1:
                raise ValueError
        except ValueError as error:
            raise ValueError('Listing prices and MOQs must be valid numbers.') from error
    if products != set('ABC'):
        raise ValueError('Include comparable listings for all three products.')
    return rows


def plan_check(offer, config):
    return calculate(offer, config['budget'], config['inventory_limit'], config['protected_cash'])
