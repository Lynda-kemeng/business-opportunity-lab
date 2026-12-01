import copy, csv, hashlib, io, json, os, sqlite3
from pathlib import Path
import pandas as pd
import streamlit as st
from finance import calculate
from reviews import parse_reviews, analyze, llm_analyze
from simulator import simulate
from storage import save, history
from pilot import recommend
from panels import evaluation_panel, pilot_panel, read_csv
from workflow import SELLER_PROFILES, SOURCE_TYPES, import_listings, import_offers

ROOT=Path(__file__).parent
st.set_page_config(page_title='business-opportunity-lab',page_icon='◈',layout='wide',initial_sidebar_state='expanded')
st.markdown('''<style>
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap');
:root{--accent:#176c58} .stApp{background:#f6f8f6;color:#142d28} [data-testid="stSidebar"]{background:#eaf1ed;border-right:1px solid #d5e0da} html,body,[class*="css"]{font-family:Manrope,system-ui,sans-serif} .block-container{padding-top:2rem;max-width:1240px} h1,h2,h3{letter-spacing:-.045em;color:#173d32} .eyebrow{font-size:11px;letter-spacing:.16em;color:#53746a;text-transform:uppercase;font-weight:800;margin-bottom:8px} .hero{background:#163f35;color:#fff;padding:25px 30px;border-radius:18px;margin-bottom:22px} .hero h1{color:white;font-size:34px;margin:0 0 6px} .hero p{color:#cae0d8;margin:0;font-size:15px} [data-testid="stMetric"]{background:#fff;border:1px solid #dce7df;border-radius:14px;padding:16px} [data-testid="stMetricValue"]{color:#194e40;font-weight:700} [data-testid="stVerticalBlockBorderWrapper"]{background:#fff;border-radius:14px} .stButton button[kind="primary"]{background:#176c58;border:0;color:white} .stButton button{border-radius:8px} .stTabs [data-baseweb="tab-list"]{gap:15px} .subtle{font-size:13px;color:#577267} footer{visibility:hidden}
</style>''',unsafe_allow_html=True)
PAGES=['01  Setup','02  Compare','03  Check costs','04  Decide']
S=st.session_state
PUBLIC_DEMO = os.getenv('LAB_PUBLIC_DEMO', '1') != '0'
if PUBLIC_DEMO and 'decision_database' not in S:
    S.decision_database = sqlite3.connect(':memory:', check_same_thread=False)
decision_database = S.get('decision_database') if PUBLIC_DEMO else None
if 'config' not in S:
    S.config=json.loads((ROOT/'data/market.json').read_text()); S.reviews=parse_reviews((ROOT/'data/reviews.csv').read_text(),True); S.selected='B'; S.page=PAGES[0]; S.analysis=None; S.analysis_label='Keyword matching'; S.sim=None; S.review_verified=False; S.evidence_note=''; S.project='Kitchen storage for US renters'; S.revision=0; S.pilots={}; S.listings=[]; S.parent_id=None; S.draft_notes=''

def go(page): S.page=PAGES[page]
def money(v): return f'${v:,.2f}'
def config_fingerprint(): return hashlib.sha256(json.dumps(S.config,sort_keys=True).encode()).hexdigest()
def calc(p,sold=None): return calculate(p,S.config['budget'],S.config['inventory_limit'],S.config['protected_cash'],sold)
def observed_reviews():
    return [r for r in S.reviews if r.get('source_type') == 'Observed']

def replace_reviews(rows):
    S.reviews = rows
    S.analysis = None
    S.review_verified = False
    S.revision += 1
    st.rerun()

def restore(record_id, payload):
    S.config = copy.deepcopy(payload['inputs'])
    S.project = payload['project']
    S.selected = payload['candidate']
    S.reviews = copy.deepcopy(payload['reviews'])
    S.analysis = payload.get('analysis')
    S.analysis_label = payload.get('analysis_label', 'Keyword matching')
    S.evidence_note = payload.get('review_corrections', '')
    S.listings = copy.deepcopy(payload.get('listings', []))
    S.pilots = copy.deepcopy(payload.get('pilots', {}))
    S.sim = copy.deepcopy(payload.get('simulation'))
    S.parent_id = record_id
    S.draft_notes = payload.get('notes', '')
    S.review_verified = False
    S.revision += 1
    go(0)

def current(): return next(p for p in S.config['products'] if p['id']==S.selected)
def nav(prev=None,nxt=None):
    a,b=st.columns(2)
    if prev is not None: a.button('← Back',on_click=go,args=(prev,),width='stretch')
    if nxt is not None: b.button('Continue →',on_click=go,args=(nxt,),type='primary',width='stretch')
def title(n,name,desc):
    st.markdown(f'<div class="eyebrow">business-opportunity-lab / STEP {n} OF 4</div><div class="hero"><h1>{name}</h1><p>{desc}</p></div>',unsafe_allow_html=True)
def show_metrics(f):
    if not f['complete']: st.error('; '.join(f['errors'])); return
    cols=st.columns(4)
    for col,l,v in zip(cols,['Contribution / sale','Required cash','Break-even sales','Profit at sell-out'],[money(f['margin']),money(f['required_cash']),f['break_even'] if f['break_even'] is not None else 'N/A',money(f['full_profit'])]): col.metric(l,v)

def edit_offer(p):
    product_id = p['id']
    prefix = f'{S.revision}_{product_id}_'
    previous = p.copy()
    st.caption('Blank inputs are flagged as missing.')
    a,b=st.columns(2)
    for idx,(k,label) in enumerate([('price','Selling price ($)'),('landed','Landed unit cost ($)'),('delivery','Delivery per sale ($)'),('fees','Platform fees per sale ($)'),('refund','Expected refunds per sale ($)'),('setup','Setup cost ($)'),('ads','Advertising ($)')]):
        p[k]=[a,b][idx%2].number_input(label,min_value=0.0,value=float(p[k]) if p.get(k) is not None else None,step=.1,key=prefix+k)
    a,b=st.columns(2)
    p['moq']=a.number_input('Minimum order quantity',min_value=1,value=int(p['moq']) if p.get('moq') is not None else None,step=1,key=prefix+'moq')
    p['quantity']=b.number_input('Proposed order quantity',min_value=1,value=int(p['quantity']) if p.get('quantity') is not None else None,step=1,key=prefix+'quantity')
    p['dimensions']=st.text_input('Product measurements / cabinet clearance',p.get('dimensions',''),key=prefix+'dimensions'); p['features']=st.text_input('Product features',p['features'],key=prefix+'features')
    p['source'] = st.text_input('Supplier / listing source and verification reference',p.get('source',''),key=prefix+'source')
    p['in_stock'] = st.checkbox('Supplier has stock',p['in_stock'],key=prefix+'in_stock')
    a,b=st.columns(2)
    p['source_type'] = a.selectbox('Offer source type', SOURCE_TYPES,
        index=SOURCE_TYPES.index(p.get('source_type', 'Assumed')), key=prefix+'source_type')
    quotes = ['Unverified', 'Verified'] if p['source_type'] == 'Observed' else ['Assumed' if p['source_type'] == 'Assumed' else 'Unverified']
    quote_fields = ('landed', 'moq', 'source', 'source_type', 'in_stock')
    quote_changed = any(p.get(field) != previous.get(field) for field in quote_fields)
    quote_token = hashlib.sha256(json.dumps([p.get(field) for field in quote_fields]).encode()).hexdigest()[:16]
    quote_index = quotes.index(previous['quote_status']) if not quote_changed and previous['quote_status'] in quotes else 0
    p['quote_status'] = b.selectbox('Quote evidence', quotes, index=quote_index,
        key=prefix+'quote_'+quote_token, disabled=p['source_type'] != 'Observed')
    dimensions_changed = p['dimensions'] != previous.get('dimensions')
    fit_token = hashlib.sha256(p['dimensions'].encode()).hexdigest()[:16]
    p['fit_status'] = st.selectbox('Product fit', ['Unverified','Verified'],
        index=int(not dimensions_changed and previous['fit_status'] == 'Verified'),key=prefix+'fit_'+fit_token)

with st.sidebar:
    st.markdown('### ◈ business-opportunity-lab')
    st.caption('GROUP 14  ·  MIS3012')
    st.radio('WORKSPACE',PAGES,key='page')
    st.divider(); st.caption('SELLER PROFILE'); st.metric('Available cash',money(S.config['budget'])); st.caption(f"Inventory limit {money(S.config['inventory_limit'])}  ·  Reserve {money(S.config['protected_cash'])}")
    st.divider(); st.caption('Decision support, not a sales prediction. Sample offers and reviews are synthetic or assumed.')
    with st.expander('Optional AI settings'):
        api = '' if PUBLIC_DEMO else os.getenv('LLM_API_KEY', '')
        if api:
            base = os.getenv('LLM_BASE_URL', 'https://api.openai.com/v1')
            model = os.getenv('LLM_MODEL', 'gpt-4o-mini')
            st.caption(f'Configured model: {model}')
        else:
            api = st.text_input('API key',type='password',key='llm_key')
            base = 'https://api.openai.com/v1'
            model = st.text_input('OpenAI model',value='gpt-4o-mini',key='llm_model')
        st.caption('AI analysis sends supplied review text to the configured provider after you confirm permission.')

if S.page==PAGES[0]:
    title(1,'Set up your opportunity','Start with your cash constraints, customer evidence and three comparable product offers.')
    with st.container(border=True):
        st.subheader('Seller profile')
        if S.parent_id is not None:
            st.info(f'Revising decision #{S.parent_id}. Review the restored evidence before confirming a test.')
        S.project=st.text_input('Project / market',S.project,key=f'project_{S.revision}')
        presets, source = st.columns([2, 1])
        profile = presets.selectbox('Example seller profile', list(SELLER_PROFILES), index=1)
        S.config['seller_source_type'] = source.selectbox('Seller limits source type', SOURCE_TYPES,
            index=SOURCE_TYPES.index(S.config.get('seller_source_type', 'Assumed')),key=f'limits_type_{S.revision}')
        if presets.button('Apply example seller limits'):
            S.config.update(zip(('budget','inventory_limit','protected_cash'), SELLER_PROFILES[profile]))
            S.config['seller_source_type'] = 'Assumed'
            S.revision += 1
            st.rerun()
        a,b,c=st.columns(3)
        for col,k,l in [(a,'budget','Available budget ($)'),(b,'inventory_limit','Inventory spending limit ($)'),(c,'protected_cash','Protected cash ($)')]: S.config[k]=col.number_input(l,min_value=0.,value=float(S.config[k]),step=10.,key=f'{S.revision}_{k}')
    left,right=st.columns([1,1])
    with left,st.container(border=True):
        st.subheader('Customer reviews'); st.caption('CSV with review, optional review_id, product, source_type and source_ref. TXT: one review per line.')
        file=st.file_uploader('Upload CSV or TXT',type=['csv','txt']);
        if file and st.button('Import reviews',type='primary'):
            try:
                rows = parse_reviews(file.getvalue().decode('utf-8-sig'),file.name.lower().endswith('.csv'))
                if not rows:
                    raise ValueError('The file contains no usable reviews.')
                replace_reviews(rows)
            except ValueError as error:
                st.error(str(error))
        if st.button('Use synthetic sample reviews'):
            replace_reviews(parse_reviews((ROOT/'data/reviews.csv').read_text(),True))
        if st.button('Load synthetic 120-review evaluation fixture'):
            replace_reviews(parse_reviews((ROOT/'data/reviews_fixture.csv').read_text(), True))
        st.download_button('Download sample CSV',(ROOT/'data/reviews.csv').read_bytes(),'sample_reviews.csv','text/csv')
        st.download_button('Download 120-review fixture', (ROOT/'data/reviews_fixture.csv').read_bytes(),
                           'reviews_fixture.csv', 'text/csv')
        st.metric('Unique reviews',len(S.reviews)); st.dataframe(pd.DataFrame(S.reviews),hide_index=True,width='stretch',height=210)
    with right,st.container(border=True):
        st.subheader('Three product offers'); st.caption('Edit each supplier offer. All prefilled values are assumed, not observed quotes.')
        for p in S.config['products']:
            with st.expander(f"{p['id']} · {p['name']}"): edit_offer(p)
        with st.expander('Import supplier offers and comparable listings'):
            quotes = st.file_uploader('Supplier offers JSON', type='json', key='quotes')
            if quotes and st.button('Apply imported offers'):
                try:
                    S.config = import_offers(S.config, json.loads(quotes.getvalue().decode('utf-8-sig')))
                except (ValueError, TypeError) as error:
                    st.error(str(error))
                else:
                    S.revision += 1
                    st.rerun()
            listings = st.file_uploader('Comparable listings CSV', type='csv', key='listings_file')
            if listings and st.button('Apply comparable listings'):
                try:
                    S.listings = import_listings(read_csv(listings))
                    st.success(f'{len(S.listings)} comparable listings loaded.')
                except ValueError as error:
                    st.error(str(error))
            listing_data = (ROOT/'data/listings_fixture.csv').read_text()
            if st.button('Load 9 synthetic listings'):
                S.listings = import_listings(list(csv.DictReader(io.StringIO(listing_data))))
            st.download_button('Download listing CSV template', listing_data, 'listings_template.csv', 'text/csv')
        st.download_button('Export current inputs',json.dumps(S.config,indent=2),'market.json','application/json')
    nav(nxt=1)
elif S.page==PAGES[1]:
    title(2,'Compare the opportunities','Use customer evidence and comparable product information to shortlist a product.')
    with st.container(border=True):
        st.subheader('Customer evidence'); a,b=st.columns(2)
        if a.button('Analyze reviews (offline)',width='stretch'): S.analysis=analyze(S.reviews); S.analysis_label='Keyword matching (not LLM)'
        consent = b.checkbox('I have permission to send these reviews to the provider', disabled=not bool(api))
        if b.button('Analyze with AI',width='stretch',disabled=not (api and consent)):
            try:
                with st.spinner('Analyzing review themes...'): S.analysis=llm_analyze(S.reviews,api,base,model); S.analysis_label='LLM themes with original source quotations'
            except Exception as e: st.error(f'AI analysis unavailable: {type(e).__name__}. Use offline analysis or check settings.')
        results=S.analysis if S.analysis is not None else analyze(S.reviews); st.caption((S.analysis_label if S.analysis is not None else 'Offline keyword preview')+' · Topic counts overlap. Review excerpts do not establish market demand.')
        for t in results:
            with st.expander(f"{t['topic']} · {t['count']} excerpts",expanded=True):
                st.write(t['summary'])
                for r in t['evidence']:
                    st.text(f"“{r['review']}” — {r['review_id']} / {r['product']} / {r['source_type']}")
                    if r.get('source_ref'):
                        st.text(r['source_ref'])
        if not results: st.info('No matching evidence. Add reviews or research more.')
        st.caption('Mark as verified only when genuine reviews have been checked against their sources.')
        observed = observed_reviews()
        traceable = bool(observed) and all(row.get('source_ref') for row in observed)
        if observed and not traceable:
            st.info('Add a source_ref for each observed review before verifying.')
        review_key = hashlib.sha256(json.dumps(S.reviews, sort_keys=True).encode()).hexdigest()[:20]
        S.review_verified=st.checkbox('I verified the observed review sources',
            value=S.review_verified if traceable else False,disabled=not traceable,key=f'review_{review_key}_{S.revision}')
        S.evidence_note=st.text_area('Evidence corrections / uncertainties',S.evidence_note,
            placeholder='Record contradictory comments, source links or limitations.',key=f'evidence_{S.revision}')
    st.subheader('Product comparison'); cards=st.columns(3)
    rows=[]
    for col,p in zip(cards,S.config['products']):
        f=calc(p); rows.append({'Product':p['id']+' · '+p['name'],'Price':p['price'],'Landed cost':p['landed'],'MOQ':p['moq'],'Quantity':p['quantity'],'Required cash':f.get('required_cash'),'Quote':p['quote_status'],'Dimensions':p['dimensions'] or 'Missing','Fit':p['fit_status'],'Source type':p.get('source_type','Assumed'),'Delivery per sale':p['delivery'],'Fees per sale':p['fees'],'Refund allowance':p['refund'],'Setup':p['setup'],'Advertising':p['ads'],'Financial flags':', '.join(f['errors']),'Finance':'Pass' if f['valid'] else 'Check / revise'})
        with col,st.container(border=True):
            st.caption('PRODUCT '+p['id']); st.subheader(p['name']); st.metric('Selling price',money(p['price']) if p['price'] is not None else 'Missing'); st.write('**Strength:** '+p['strength']); st.write('**Risk:** '+p['weakness']); st.write(p['features']); st.caption('Dimensions: '+(p['dimensions'] or 'Missing')); st.caption('Quote: '+p['quote_status']); st.write('Financial checks: '+('Pass' if f['valid'] else 'Needs revision'))
    st.dataframe(pd.DataFrame(rows),hide_index=True,width='stretch')
    if S.listings:
        with st.expander('Comparable listings'):
            st.dataframe(pd.DataFrame(S.listings), hide_index=True)
    product_labels = {f"{item['id']} · {item['name']}": item['id'] for item in S.config['products']}
    initial = list(product_labels.values()).index(S.selected)
    S.selected = product_labels[st.radio('Shortlist a candidate', list(product_labels), index=initial, horizontal=True)]
    nav(prev=0,nxt=2)
elif S.page==PAGES[2]:
    title(3,'Check profit & cash','Calculate whether the proposed order fits your limits, before committing any money.')
    p=current(); st.subheader(p['id']+' · '+p['name']); st.caption('Update inputs in Setup; all calculations and decisions refresh using the latest saved session inputs.')
    st.button('Edit supplier offer / MOQ',on_click=go,args=(0,)); f=calc(p); show_metrics(f)
    if f['complete']:
        a,b=st.columns([1,1])
        with a,st.container(border=True):
            st.subheader('Cash allocation'); items={'Inventory':f['inventory'],'Selling-cost reserve':p['quantity']*f['variable'],'Setup + advertising':f['fixed'],'Protected cash':f['protected_cash']}; st.bar_chart(pd.DataFrame({'USD':items}),horizontal=True); st.metric('Cash remaining above reserves',money(f['headroom'])); st.caption('Selling-cost reserve is for liquidity; it is not an extra profit expense.')
        with b,st.container(border=True):
            st.subheader('Financial guardrails')
            for k,v in f['checks'].items(): st.write(('✓ ' if v else '✗ ')+k)
            if f['valid']: st.success('Proposed order passes financial checks.')
            else: st.error('Real test blocked. Revise or stop.')
            st.metric('Cash recovery sales (no salvage)',f['cash_recovery'] if f['cash_recovery'] is not None else 'N/A'); st.caption('Cash recovery assumes unsold inventory has no recoverable value.')
        with st.container(border=True):
            st.subheader('What if fewer units sell?'); sold=st.slider('Units sold',0,int(p['quantity']),int(p['quantity']),key=f'sold_{p["id"]}_{p["quantity"]}'); st.metric('Estimated accounting profit',money(calc(p,sold)['profit'])); q=int(p['quantity']); step=max(1,q//200); xs=sorted(set(range(0,q+1,step))|{q,sold}); st.line_chart(pd.DataFrame({'Units sold':xs,'Estimated profit':[calc(p,x)['profit'] for x in xs]}).set_index('Units sold'))
            with st.expander('Calculation formulas'):
                st.latex(r'm=P-c-v,\quad \Pi(Q)=Qm-A-K'); st.latex(r'I=qc,\quad C=qc+qv+A+K+H'); st.latex(r'Q_{BE}=\lceil(A+K)/m\rceil'); st.latex(r'Q_{cash}=\lceil(qc+A+K)/(P-v)\rceil')
    nav(prev=1,nxt=3)
else:
    title(4,'Choose your next action','Make a traceable decision, experiment with synthetic buyers, and save the result.')
    p=current(); f=calc(p); fingerprint=config_fingerprint(); show_metrics(f)
    st.subheader('Evidence and confirmation')
    observed = observed_reviews()
    pilot = pilot_panel(p, S.config)
    evidence_key=hashlib.sha256(json.dumps([S.revision,S.config,S.reviews,S.selected,S.review_verified,pilot],sort_keys=True).encode()).hexdigest()[:20]
    demand=st.checkbox('I have independently checked real demand evidence',key='demand_'+evidence_key); note=st.text_input('Demand evidence source / pilot reference',key='demand_note_'+evidence_key,disabled=not demand); confirmed=st.checkbox('I confirm the proposed test quantity and spending ceiling',key='confirm_'+evidence_key,disabled=not f['valid'])
    pilot_supports = pilot and pilot['record']['source_type'] == 'Observed' and all(pilot['outcome']['checks'].values())
    demand_supported = (demand and bool(note.strip())) or bool(pilot_supports)
    action,reason=recommend(p,f,S.review_verified and bool(observed),demand_supported,confirmed,pilot)
    with st.container(border=True):
        st.markdown('**RECOMMENDED NEXT ACTION**'); st.subheader(action); st.write(reason); st.write(f"Candidate: **{p['name']}** · Proposed quantity: **{p.get('quantity')}**")
        if f['complete']: st.write(f"Spending ceiling excluding protected cash: **{money(f['required_cash']-f['protected_cash'])}**")
        next_steps=['Check product dimensions / cabinet clearance','Confirm supplier quote, delivery and MOQ','Verify customer evidence and demand','Set advertising ceiling and pilot success criteria']
        if pilot and pilot['record']['source_type'] == 'Observed':
            next_steps = [f'Address pilot outcome: {name}' for name, passed in pilot['outcome']['checks'].items() if not passed] + next_steps
        if not f['valid'] and f['complete']: next_steps=['Resolve '+x for x in f['errors']]+next_steps
        checked=[x for i,x in enumerate(next_steps) if st.checkbox(x,key=f'next_{evidence_key}_{i}')]
        choices=['Research further','Revise','Stop'] if action!='SMALL TEST' else ['Small test','Research further','Revise','Stop']; default='Small test' if action=='SMALL TEST' else 'Revise' if action=='REVISE / STOP' else 'Research further'; chosen=st.selectbox('Record your decision',choices,index=choices.index(default),key='decision_'+evidence_key+action); reason_note=st.text_area('Decision notes / reason for revision',value=S.draft_notes,key=f'reason_{S.revision}_{S.selected}')
    st.subheader('100-round market simulation'); st.warning('Synthetic software experiment only. The simulation may include unaffordable offers for comparison; it does not authorize a purchase or prove demand.')
    a,b=st.columns(2); seed=a.number_input('Random seed',min_value=0,value=int(S.config['seed']),step=1); mode=b.selectbox('Experiment mode',['Joint market — A, B, C','Matched focal markets — separately'])
    repeats=st.number_input('Seed repetitions',min_value=1,max_value=20,value=1,step=1,
                            help='Consecutive seeds keep the same offers. Focal products share buyers within each seed.')
    if st.button('Run 100-round simulation',type='primary'):
        try:
            modes = list('ABC') if mode.startswith('Matched') else [None]
            out = [simulate(S.config, run_seed, focal) for run_seed in range(int(seed), int(seed)+int(repeats))
                   for focal in modes]
            S.sim={'fingerprint':fingerprint,'results':out,'inputs':copy.deepcopy(S.config)}
        except Exception as e: st.error(f'Simulation failed: {e}')
    if S.sim:
        if S.sim['fingerprint']!=fingerprint: st.info('Inputs have changed since this run. Rerun to evaluate current inputs; old results are retained separately.')
        else:
            results = S.sim['results']
            summary = pd.DataFrame([{**row, 'seed': run['seed']} for run in results for row in run['summary']])
            st.dataframe(summary,hide_index=True,width='stretch')
            averages = summary.groupby('product')[['sold','remaining','profit']].mean().round(2)
            st.bar_chart(averages[['sold', 'remaining']])
            if summary['seed'].nunique() > 1:
                st.caption('Mean results across seeds')
                st.dataframe(averages)
            st.caption(f"Seeds {summary['seed'].min()}–{summary['seed'].max()} · 100 trading rounds and 100 synthetic profiles per market")
        st.download_button('Download results + buyer profiles + transaction / round logs',json.dumps(S.sim,indent=2),'simulation_results.json','application/json',on_click='ignore')
    if st.button('Save decision to history',type='primary'):
        payload={'parent_id':S.parent_id,'pilots':copy.deepcopy(S.pilots),'pilot_result':pilot,'listings':S.listings,'analysis':S.analysis,'analysis_label':S.analysis_label,'project':S.project,'inputs':copy.deepcopy(S.config),'candidate':p['id'],'recommendation':action,'chosen_decision':chosen,'reason':reason,'notes':reason_note,'financial_results':f,'quantity':p.get('quantity'),'spending_ceiling':f.get('required_cash',0)-f.get('protected_cash',0) if f['complete'] else None,'next_checks':next_steps,'completed_checks':checked,'reviews':S.reviews,'review_corrections':S.evidence_note,'review_verified':S.review_verified,'demand_reference':note,'confirmed':confirmed,'simulation':S.sim if S.sim and S.sim['fingerprint']==fingerprint else None}
        try:
            rid=save(payload, session_database=decision_database)
        except (OSError, ValueError, sqlite3.Error) as error:
            st.error(f'Decision could not be saved: {error}')
        else:
            S.parent_id = rid
            st.success(f'Decision #{rid} saved.')
    with st.expander('Saved decision history'):
        st.caption('Open a saved decision as a new draft and inspect or export its original record.')
        if PUBLIC_DEMO:
            st.caption('History stays in this browser session. Export records before closing or reloading the page.')
        try:
            records = history(session_database=decision_database)
        except (OSError, sqlite3.Error) as error:
            st.error(f'Decision history is unavailable: {error}')
            records = []
        if not records:
            st.info('Saved decisions will appear here.')
        for i,t,r in records:
            parent = f" · revises #{r['parent_id']}" if r.get('parent_id') else ''
            st.write(f"#{i} · {t[:19]} UTC · {r['candidate']} · {r['chosen_decision']}{parent}")
            st.caption(r['reason'])
            if r.get('pilot_result'):
                outcome = r['pilot_result']['outcome']
                st.write(f"Pilot accounting profit {money(outcome['accounting_profit'])} · cash after payments {money(outcome['cash_after_payments'])}")
            left, right = st.columns(2)
            left.button(f'Reopen decision #{i}',key=f'reopen_{i}',on_click=restore,args=(i,r))
            right.download_button(f'Export record #{i}',json.dumps(r,indent=2),f'decision_{i}.json','application/json',key=f'export_{i}',on_click='ignore')
    evaluation_panel(S.config, S.reviews, S.analysis if S.analysis is not None else analyze(S.reviews))
    nav(prev=2)
