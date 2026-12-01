"""Streamlit panels for pilot results and Report 1 evaluation."""
import csv
import io
from pathlib import Path

import pandas as pd
import streamlit as st

from evaluation import baseline_comparison, review_scores, usability_summary
from pilot import CASH_FIELDS, reconcile

PILOT_LABELS = (
    'Inventory purchase and inbound shipping ($)', 'Gross sales revenue ($)', 'Outbound delivery ($)',
    'Platform fees ($)', 'Paid refunds ($)', 'Setup spend ($)', 'Advertising spend ($)',
    'Gross payments received before refunds ($)',
)


def read_csv(file):
    reader = csv.DictReader(io.StringIO(file.getvalue().decode('utf-8-sig')))
    if not reader.fieldnames:
        raise ValueError('Upload a CSV with headers.')
    return list(reader)


def pilot_panel(offer, config):
    state = st.session_state
    record = state.pilots.get(offer['id'], {})
    with st.expander('Record and reconcile a pilot', expanded=bool(record)):
        st.caption('Record completed pilot results. Enter gross revenue before refunds. Returned stock and salvage are excluded from this model.')
        with st.form(f'pilot_{offer["id"]}_{state.revision}'):
            sources = ['Observed', 'Synthetic']
            source = st.selectbox('Pilot evidence type', sources, index=sources.index(record.get('source_type', 'Synthetic')))
            reference = st.text_input('Pilot record reference', value=record.get('reference', ''),
                                      placeholder='Order summary, internal pilot ID or synthetic fixture')
            cols = st.columns(3)
            count_labels = ('Units purchased', 'Units sold', 'Minimum sales target set before pilot')
            count_keys = ('units_bought', 'units_sold', 'minimum_sales')
            counts = {key: col.number_input(label, min_value=0 if key == 'units_sold' else 1,
                                            value=record.get(key, 0 if key == 'units_sold' else 1), step=1)
                      for col, label, key in zip(cols, count_labels, count_keys)}
            cols = st.columns(2)
            amounts = {key: cols[i % 2].number_input(label, min_value=0.0, value=float(record.get(key, 0)),
                                                     step=1.0, format='%.2f')
                       for i, (key, label) in enumerate(zip(CASH_FIELDS, PILOT_LABELS))}
            submitted = st.form_submit_button('Apply pilot results', type='primary')
        if submitted:
            new_record = dict(source_type=source, reference=reference.strip(), **counts, **amounts)
            try:
                reconcile(new_record, config['budget'], config['inventory_limit'], config['protected_cash'])
            except ValueError as error:
                st.error(str(error))
            else:
                state.pilots[offer['id']] = record = new_record
        if not record:
            return None
        outcome = reconcile(record, config['budget'], config['inventory_limit'], config['protected_cash'])
        st.caption(f'{record["source_type"]} pilot · {record["reference"]}')
        cols = st.columns(4)
        for col, label, key in zip(cols, ['Accounting profit', 'Cash after payments', 'Uncollected receipts', 'Unsold units'],
                                   ['accounting_profit', 'cash_after_payments', 'receivables', 'unsold_units']):
            value = outcome[key]
            col.metric(label, str(value) if key == 'unsold_units' else f'${value:,.2f}')
        st.write(f"Conservative initial cash required including reserve: ${outcome['required_cash']:,.2f}")
        st.write('Initial cash outlay recovered.' if outcome['cash_recovered'] else 'Initial cash outlay has yet to be recovered.')
        for name, passed in outcome['checks'].items():
            st.write(f'{"Pass" if passed else "Review"} · {name}')
        if record['source_type'] == 'Synthetic':
            st.info('Synthetic pilot figures are for demonstration. Use observed evidence to affect a real recommendation.')
        if st.button('Clear pilot from current draft', key='clear_pilot'):
            del state.pilots[offer['id']]
            state.revision += 1
            st.rerun()
        return {'record': record, 'outcome': outcome}


def evaluation_panel(config, reviews, analysis):
    with st.expander('Report 1 evaluation tools'):
        st.caption('Use the templates to collect evidence. The app summarizes submitted observations and runs synthetic market comparisons.')
        topics, sellers, usability = st.tabs(['Review accuracy', 'Seller baseline', 'Usability'])
        with topics:
            st.write('Label topics independently and hold out the reviews used for scoring.')
            st.download_button('Download human label template', 'review_id,topic,split\nR001,Installation,held-out\n',
                               'review_labels.csv', 'text/csv')
            fixture_path = Path(__file__).with_name('data') / 'review_fixture_labels.csv'
            st.download_button('Download synthetic fixture labels', fixture_path.read_bytes(),
                               'synthetic_fixture_labels.csv', 'text/csv')
            labels = st.file_uploader('Upload human topic labels', type='csv')
            if labels and st.button('Score current review analysis'):
                try:
                    result = review_scores(analysis, reviews, read_csv(labels))
                    st.json(result)
                    st.download_button('Download review evaluation', pd.DataFrame([result]).to_csv(index=False),
                                       'review_evaluation.csv', 'text/csv', on_click='ignore')
                except ValueError as error:
                    st.error(str(error))
        with sellers:
            st.write('Provide both decisions for each seller profile using the same offers. Keep the baseline decision independent of this app.')
            rows = ['profile,method,choice']
            rows += [f'{profile},{method},' for profile in ('200', '500', '1000') for method in ('App', 'LLM + spreadsheet')]
            st.download_button('Download paired decision template', '\n'.join(rows) + '\n', 'baseline_choices.csv', 'text/csv')
            choices = st.file_uploader('Upload seller decisions', type='csv')
            if choices and st.button('Compare seller decisions over five seeds'):
                try:
                    result = baseline_comparison(config, read_csv(choices), range(1401, 1406))
                    st.dataframe(result, hide_index=True)
                    st.download_button('Download seller evaluation', pd.DataFrame(result).to_csv(index=False),
                                       'seller_evaluation.csv', 'text/csv', on_click='ignore')
                except ValueError as error:
                    st.error(str(error))
        with usability:
            st.write('Ask 6–8 beginners to choose a product, then revise after changing B’s MOQ from 10 to 11. Record time, critical errors and whether they explain the change.')
            st.download_button('Download usability worksheet',
                               'participant_id,source_type,seconds,critical_errors,completed,explained,revised_after_moq\n',
                               'usability_observations.csv', 'text/csv')
            observations = st.file_uploader('Upload usability observations', type='csv')
            if observations and st.button('Summarize usability'):
                try:
                    result = usability_summary(read_csv(observations))
                    st.dataframe(result, hide_index=True)
                    st.download_button('Download usability summary', pd.DataFrame(result).to_csv(index=False),
                                       'usability_summary.csv', 'text/csv', on_click='ignore')
                except ValueError as error:
                    st.error(str(error))
