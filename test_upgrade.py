import csv
import io
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from evaluation import baseline_comparison, review_scores, usability_summary
from finance import calculate
from pilot import recommend, reconcile
from reviews import AIAnalysisError, analyze, llm_analyze, parse_reviews
from urllib.error import HTTPError
from simulator import simulate
from storage import history, save
from workflow import import_listings, import_offers

ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / 'data/market.json').read_text())
PILOT = dict(source_type='Observed', reference='TEST FIXTURE', units_bought=10, units_sold=5,
             minimum_sales=6, landed_spend=90, sales_revenue=149.50, delivery_spend=15,
             platform_fees=15, refunds=5, setup_spend=40, ad_spend=40, receipts_collected=100)


class UpgradeTests(unittest.TestCase):
    def test_pilot_profit_cash_and_decision(self):
        outcome = reconcile(PILOT, 500, 100, 150)
        self.assertEqual((outcome['accounting_profit'], outcome['cash_after_payments'],
                          outcome['receivables'], outcome['unsold_units']), (-10.50, 395.0, 49.50, 5))
        offer = CONFIG['products'][1]
        forecast = calculate(offer, 500, 100, 150)
        record = {'record': PILOT, 'outcome': outcome}
        self.assertEqual(recommend(offer, forecast, False, False, False, record)[0], 'REVISE / STOP')
        record['record'] = dict(PILOT, source_type='Synthetic')
        self.assertEqual(recommend(offer, forecast, False, False, False, record)[0], 'RESEARCH FURTHER')
        with self.assertRaises(ValueError):
            reconcile(dict(PILOT, receipts_collected=200), 500, 100, 150)
        with self.assertRaises(ValueError):
            reconcile(dict(PILOT, units_sold=11), 500, 100, 150)

    def test_supplier_import_and_synthetic_quote_gate(self):
        package = json.loads(json.dumps(CONFIG))
        package['products'][1].update(source_type='Synthetic', quote_status='Verified', moq=11)
        result = import_offers(CONFIG, package)
        self.assertEqual(result['products'][1]['quote_status'], 'Unverified')
        self.assertEqual(CONFIG['products'][1]['moq'], 10)
        self.assertFalse(calculate(result['products'][1], 500, 100, 150)['valid'])
        offer = dict(result['products'][1], moq=10, quote_status='Verified', fit_status='Verified', dimensions='10 in')
        forecast = calculate(offer, 500, 100, 150)
        self.assertEqual(recommend(offer, forecast, True, True, True)[0], 'RESEARCH FURTHER')
        with (ROOT / 'data/listings_fixture.csv').open() as file:
            self.assertEqual(len(import_listings(list(csv.DictReader(file)))), 9)

    def test_traceable_llm_and_held_out_fixture(self):
        rows = parse_reviews((ROOT / 'data/reviews_fixture.csv').read_text(), True)
        with (ROOT / 'data/review_fixture_labels.csv').open() as file:
            labels = list(csv.DictReader(file))
        self.assertEqual(len(rows), 120)
        self.assertEqual(Counter(row['split'] for row in labels), {'development': 80, 'held-out': 40})
        offline = review_scores(analyze(rows), rows, labels)
        self.assertEqual(offline['Exact quote rate (all displayed evidence)'], 1)
        simulated_response = {'choices': [{'message': {'content': json.dumps({'themes': [
            {'topic': 'Installation', 'summary': 'Fixture summary', 'evidence_ids': ['FX001', 'FAKE', 'FX001']}
        ]})}}]}
        with patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(simulated_response).encode())):
            result = llm_analyze(rows, 'test-key', 'https://example.org/v1', 'test-model')
        self.assertEqual(result[0]['evidence'], [rows[0]])

    def test_ai_error_reports_format_and_provider_status(self):
        base = 'https://api.openai.com/v1'
        with patch('reviews.request_completion', return_value={
            'choices': [{'message': {'content': '{"unexpected": []}'}}],
        }):
            with self.assertRaisesRegex(AIAnalysisError, 'expected review analysis'):
                llm_analyze([], 'test-key', base, 'gpt-4o-mini')

        for status, code, expected in (
            (401, 'invalid_api_key', 'rejected the API key'),
            (429, 'insufficient_quota', 'out of quota'),
            (404, 'model_not_found', 'access the selected model'),
        ):
            body = io.BytesIO(json.dumps({'error': {'code': code, 'message': 'PRIVATE'}}).encode())
            error = HTTPError(base, status, 'provider error', {}, body)
            with patch('reviews.request_completion', side_effect=error):
                with self.assertRaisesRegex(AIAnalysisError, expected) as caught:
                    llm_analyze([], 'test-key', base, 'gpt-4o-mini')
                self.assertNotIn('PRIVATE', str(caught.exception))

    def test_baseline_and_usability(self):
        choices = [dict(profile=profile, method=method, choice=choice)
                   for profile in ('200', '500', '1000')
                   for method, choice in [('App', 'Reject'), ('LLM + spreadsheet', 'A')]]
        comparison = baseline_comparison(CONFIG, choices, range(1401, 1404))
        self.assertEqual(len(comparison), 6)
        self.assertTrue(any(row['cash_limit_error'] for row in comparison))
        self.assertTrue(any(row['rejected_opportunity'] for row in comparison))
        self.assertTrue(all(row['runs'] == 3 for row in comparison if row['choice'] == 'A'))
        observations = [dict(participant_id=str(i), source_type='Synthetic', seconds='35',
                             critical_errors='0', completed='1', explained='1', revised_after_moq='1') for i in range(6)]
        self.assertEqual(usability_summary(observations)[0]['participants'], 6)

    def test_matched_seed_round_and_settlement_invariants(self):
        for seed in (1401, 1402, 1403):
            focal = [simulate(CONFIG, seed, p) for p in 'ABC']
            for run in focal:
                self.assertEqual(run['buyers'], focal[0]['buyers'])
                self.assertEqual(len(run['round_log']), 100)
                self.assertEqual({r['round'] for r in run['round_log']}, set(range(1,101)))
                self.assertEqual([30, 30, 20, 20], list(Counter(b['segment'] for b in run['buyers']).values()))
                self.assertEqual(len(run['transactions']), len({t['buyer'] for t in run['transactions']}))
                self.assertTrue(all(r['stock'] >= 0 for r in run['round_log']))
                self.assertEqual(run['summary'][0]['pending_after_settlement'], 0)

    def test_sqlite_versions(self):
        with tempfile.TemporaryDirectory() as tmp, patch('storage.DB', Path(tmp) / 'test.sqlite3'):
            previous = save({'value': 10})
            revision = save({'parent_id': previous, 'value': 11})
            self.assertEqual([(i, r['value']) for i, _, r in history()], [(revision, 11), (previous, 10)])
            with self.assertRaises(ValueError):
                save({'parent_id': 99, 'value': 12})


class StreamlitWorkflowTests(unittest.TestCase):
    def test_public_browser_sessions_have_isolated_history(self):
        from streamlit.testing.v1 import AppTest

        def decide_page():
            app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=20).run()
            return app.radio(key='page').set_value(app.radio(key='page').options[3]).run()

        with patch.dict(os.environ, {'LAB_PUBLIC_DEMO': '1', 'LLM_API_KEY': 'server-test-key'}):
            first, second = decide_page(), decide_page()
            self.assertFalse(first.exception or second.exception)
            save_button = next(button for button in first.button if button.label == 'Save decision to history')
            save_button.click().run()
            self.assertTrue(any(button.label == 'Reopen decision #1' for button in first.button))
            second.run()
            self.assertFalse(any(button.label.startswith('Reopen decision #') for button in second.button))
            second.radio(key='page').set_value(second.radio(key='page').options[1]).run()
            self.assertTrue(next(button for button in second.button if button.label == 'Analyze with AI').disabled)

    def test_review_form_requires_permission_and_renders_completed_result(self):
        from streamlit.testing.v1 import AppTest

        result = [{
            'topic': 'Installation', 'summary': 'Fixture summary',
            'count': 1, 'evidence': [],
        }]
        with patch.dict(os.environ, {'LAB_PUBLIC_DEMO': '1'}), patch(
            'reviews.llm_analyze', return_value=result
        ) as request:
            app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=20).run()
            app.text_input(key='llm_key').set_value('test-key').run()
            app.radio(key='page').set_value(app.radio(key='page').options[1]).run()

            def submit(label):
                next(button for button in app.button if button.label == label).click().run()

            submit('Analyze with AI')
            request.assert_not_called()
            self.assertIn('Confirm permission', app.error[0].value)

            consent = next(box for box in app.checkbox if box.label.startswith('I have permission'))
            consent.check()
            submit('Analyze with AI')
            self.assertFalse(app.exception)
            request.assert_called_once()
            self.assertEqual(app.session_state['analysis'], result)
            self.assertTrue(any(item.label == 'Installation · 1 excerpts' for item in app.expander))

            submit('Analyze reviews (offline)')
            self.assertEqual(app.session_state['analysis_label'], 'Keyword matching')
            request.assert_called_once()

    def test_full_ui_flow(self):
        from streamlit.testing.v1 import AppTest

        with tempfile.TemporaryDirectory() as tmp, patch('storage.DB', Path(tmp) / 'ui.sqlite3'), patch.dict(os.environ, {'LLM_API_KEY': '', 'LAB_PUBLIC_DEMO': '0'}):
            app = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=20).run()

            def page(index):
                app.radio(key='page').set_value(app.radio(key='page').options[index]).run()
                self.assertFalse(app.exception)

            def button(label):
                return next(element for element in app.button if element.label == label)

            def number(label):
                return next(element for element in app.number_input if element.label == label)

            def select(label):
                return next(element for element in app.selectbox if element.label == label)

            button('Load 9 synthetic listings').click().run()
            page(1)
            self.assertTrue(any(element.label == 'Comparable listings' for element in app.expander))
            self.assertTrue(button('Analyze with AI').disabled)
            page(2)
            self.assertIn(('Required cash', '$390.00'), [(m.label, m.value) for m in app.metric])
            page(3)
            self.assertIn('RESEARCH FURTHER', [element.value for element in app.subheader])
            self.assertTrue(any(element.label == 'Report 1 evaluation tools' for element in app.expander))

            select('Experiment mode').set_value('Matched focal markets — separately')
            number('Seed repetitions').set_value(2)
            button('Run 100-round simulation').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.session_state['sim']['results']), 6)
            button('Save decision to history').click().run()
            first_id = history()[0][0]

            select('Pilot evidence type').set_value('Observed')
            next(element for element in app.text_input if element.label == 'Pilot record reference').set_value('TEST FIXTURE')
            number('Units purchased').set_value(10)
            number('Units sold').set_value(5)
            number('Minimum sales target set before pilot').set_value(6)
            number('Inventory purchase and inbound shipping ($)').set_value(90.0)
            number('Gross sales revenue ($)').set_value(149.50)
            number('Gross payments received before refunds ($)').set_value(100.0)
            button('Apply pilot results').click().run()
            self.assertFalse(app.exception)
            self.assertIn('REVISE / STOP', [element.value for element in app.subheader])
            button('Save decision to history').click().run()
            self.assertEqual(history()[0][2]['parent_id'], first_id)
            self.assertIn('B', history()[0][2]['pilots'])
            self.assertEqual(history()[1][2]['pilots'], {})

            button(f'Reopen decision #{first_id}').click().run()
            self.assertEqual(app.radio(key='page').value, app.radio(key='page').options[0])
            app.number_input(key='1_B_moq').set_value(11).run()
            page(3)
            self.assertIn('REVISE / STOP', [element.value for element in app.subheader])
            self.assertTrue(any('Minimum order quantity' in element.value for element in app.markdown))
            self.assertFalse(app.exception)


if __name__ == '__main__':
    unittest.main()
