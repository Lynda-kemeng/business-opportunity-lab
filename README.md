# Business Opportunity Lab · Report 1 upgrade

MIS3012 Group 14. This upgraded Streamlit version builds on the group's
[original project](https://github.com/yz6953807-cmd/business-opportunity-lab)
and keeps its four-page seller workflow.

## Run the app

Use Python 3.10 or newer. From the extracted project folder:

    python -m venv .venv

Activate the environment on macOS or Linux:

    source .venv/bin/activate

On Windows:

    .venv\Scripts\activate

Then run:

    python -m pip install -r requirements.txt
    python -m streamlit run app.py

Open the local URL printed by Streamlit. To publish on Streamlit Community
Cloud, place the source and data files in a GitHub repository you administer.
Select its default branch and **app.py** as the entry point.

The default public demo stores decision history in a separate SQLite
database for each live browser session. Visitors can export records to
keep them. Public mode only uses the visitor's own optional API key.
For a private, trusted single-workspace instance, set **LAB_PUBLIC_DEMO**
to **0** before starting Streamlit. Set **LAB_DB_PATH** to a file on a
writable persistent volume to preserve history across restarts.

## Demo in four pages

1. **Setup.** Start with the $500 seller profile. Upload TXT or CSV reviews
   and edit the three offers manually, or import an offer JSON and a CSV of
   6–10 comparable listings. The app provides a JSON export and CSV templates.
   Offer imports require A, B and C and reset quote and fit verification.
2. **Compare.** Inspect original quotes, source labels, dimensions, costs and
   missing fields. Shortlist B. Offline review matching works without
   credentials. Observed reviews need a source_ref before verification.
3. **Check costs.** The standard ten-unit B order gives $13.90 contribution,
   $90 inventory expenditure, $390 required cash including reserve, six sales
   to break even, eight for cash recovery and $59 profit at sell-out.
4. **Decide.** The default recommendation is **RESEARCH FURTHER**. Run the
   joint or matched simulation, choose multiple seeds if needed, and export
   the results with market inputs, synthetic buyer profiles and logs. Save a
   decision, reopen it from the SQLite history and modify the MOQ to 11 while
   quantity remains 10. The recommendation becomes **REVISE / STOP**.
   Saving creates a new linked revision.

### Pilot results and decision updates

In Decide, open **Record and reconcile a pilot**. Enter stock purchased,
units sold, the previously chosen sales target, gross sales and receipts,
inventory expense, delivery, fees, refunds, advertising and setup spend.
The app calculates profit using cost of goods sold, and calculates cash
separately using collections and the full inventory outlay. It also shows
outstanding receipts, remaining units and whether the pilot met the sales,
profit, inventory and cash limits. Until actual payments settle, accounting
profit and cash recovered can differ.

For a demo, use ten units purchased, five sold, target six, $90 inventory,
$149.50 gross revenue, $100 collected, $15 delivery, $15 fees, $5 refunds,
and $40 each for setup and advertising. The app reports a $10.50 loss,
$395 cash remaining from $500, $49.50 pending collection and five unsold
units. Run this as **Synthetic** in demonstrations. An actual recorded
**Observed** pilot with the same results changes the recommendation to
**REVISE / STOP**. An observed record needs a genuine source reference.
The reconciliation models one completed pilot per candidate and version
and assumes zero salvage. The conservative cash rule assumes expenses
are paid before sales receipts arrive.

### Review analysis

Supply an OpenAI API key in the sidebar or configure **LLM_API_KEY** on the
server in private mode. A server operator can also set **LLM_BASE_URL** and **LLM_MODEL** for
an OpenAI-compatible provider. The app requires review-sharing permission
before transmitting text. Returned themes cite original review IDs. Displayed
quotations are drawn verbatim from uploaded records. Use the corrections
field to record exceptions and contradictory evidence. The integration was
tested against a mocked provider response, including unknown review IDs.
A live provider run requires valid credentials.

## Independent simulation and checks

    python simulator.py --input data/market.json --seed 1401 --output simulation_output
    python simulator.py --seed 1401 --focal B --output focal_B
    python -m unittest -v

Each market has 100 synthetic buyers and 100 trading rounds. The runner
writes input JSON, buyer profiles in the result JSON, transactions, the
round log and summary CSV. Matched focal markets use identical buyer
profiles for each product within each seed. The current simulator preserves
the existing site's modeled choices. Its simulated sale counts can differ
from Report 1's earlier illustration, which used different assumptions.
In Report 1 Scenario 2, applying the stated formula gives **$1,970**
($900 landed inventory + $700 selling-cost reserve + $220 setup and
advertising + $150 protected cash). Its text gives $1,830. At ten sales the
scenario's loss remains $81.

## Report 1 acceptance and evaluation

| Report area | Implementation and verification |
| --- | --- |
| §4.1–4.4 Setup and evidence | TXT/CSV import, duplicate handling, traceable excerpts, offline and optional LLM themes, comparable listings, side-by-side offer fields and missing-data flags |
| §4.4–4.5 Finance and decisions | Report example, MOQ, negative margin, missing costs, stock constraints, actual pilot reconciliation and immutable SQLite revision history |
| §5.1 Inputs | Ten compact synthetic demo reviews, 120 synthetic fixture reviews with 80 development and 40 held-out labels, nine synthetic listings and three seller profiles |
| §5.2 Market experiment | Standalone runner, web joint and matched modes, repeated seeds, replayable inputs and log exports. Tests cover identical seeds, buyer segments, one purchase per buyer, stock limits, 100 rounds and settlement |
| §5.3 App evaluation | Downloadable templates and analysis for review accuracy, seller baseline and usability. The pipeline has been checked with test fixtures |

For the course evaluation, collect permitted review text and supplier
observations. In **Decide → Report 1 evaluation tools**:

1. Upload independently assigned topic labels and score the current
   analysis on the held-out rows. The synthetic fixture is suitable for
   checking the pipeline. Its labels are generated from the fixture design.
2. Obtain the app and independent LLM-plus-spreadsheet decisions for the
   same three seller profiles, then import them. The tool measures invalid
   orders, cash-limit errors, rejected financially feasible options, and
   average modeled profit and unsold units across five seeds.
3. Ask 6–8 novice participants to complete the choice and MOQ-revision
   tasks. Import anonymized observations to summarize completion, elapsed
   time, critical errors, and ability to explain and revise the decision.

Real supplier quotes, observed customer data, the independent baseline
decisions and participant results are evidence-collection work. The
upgrade contains the workflows and fixtures to run those evaluations.
