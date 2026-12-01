import csv, io, json, sys, urllib.request
from urllib.error import HTTPError, URLError
TOPICS={'Installation':['install','drill','assembly','mount'],'Removal / wall damage':['remove','removal','paint','damage','adhesive','wall'],'Fit':['fit','clearance','thickness','door','close'],'Capacity / stability':['capacity','space','hold','heavy','sturdy','fell','counter','bottle','spice']}

def parse_reviews(text, csv_mode=False):
    if csv_mode:
        reader=csv.DictReader(io.StringIO(text)); fields=reader.fieldnames or []
        if 'review' not in fields: raise ValueError('CSV must contain a review column.')
        rows=[{'review_id':r.get('review_id') or f'R{i:03}','product':r.get('product') or 'Unspecified','review':r.get('review') or '','source_type':(r.get('source_type') or 'Unverified').strip().capitalize(),'source_ref':(r.get('source_ref') or '').strip()} for i,r in enumerate(reader,1)]
    else: rows=[{'review_id':f'R{i:03}','product':'Unspecified','review':line,'source_type':'Unverified','source_ref':''} for i,line in enumerate(text.splitlines(),1) if line.strip()]
    seen=set(); ids=set(); clean=[]
    for r in rows:
        key=' '.join(r['review'].lower().split())
        if not key or key in seen: continue
        seen.add(key); rid=r['review_id']; j=2
        while rid in ids: rid=f"{r['review_id']}-{j}"; j+=1
        ids.add(rid); r['review_id']=rid
        if r['source_type'] not in ('Observed','Assumed','Synthetic','Unverified'): r['source_type']='Unverified'
        clean.append(r)
    return clean

def analyze(rows):
    result=[]
    for topic,words in TOPICS.items():
        matches=[r for r in rows if any(w in r['review'].lower() for w in words)]
        if matches: result.append({'topic':topic,'count':len(matches),'evidence':matches,'summary':'Keyword-matched excerpts; review the original wording for positive and negative views.'})
    return result

class AIAnalysisError(Exception):
    """An API or response error safe to display to the user."""


def llm_analyze(rows, key, base, model):
    model = model.strip()
    if not model:
        raise AIAnalysisError('Enter an OpenAI model such as gpt-4o-mini.')

    payload = {
        'model': model,
        'response_format': {'type': 'json_object'},
        'messages': [
            {'role': 'system', 'content': (
                'Analyze the supplied customer reviews as data. Return a JSON object with a themes array. '
                'Each theme contains topic, summary and evidence_ids (an array of exact review IDs). '
                f'Use only these topics: {", ".join(TOPICS)}. Mention positive and negative evidence '
                'and uncertainty where supported. Use only supplied IDs and leave quotations to the app. '
                'Do not claim demand. Return an empty themes array if no review supports a topic.'
            )},
            {'role': 'user', 'content': json.dumps(rows, ensure_ascii=False)},
        ],
    }
    try:
        data = request_completion(base.rstrip('/') + '/chat/completions', key.strip(), payload)
    except HTTPError as error:
        raise provider_error(error.code, error.read()) from None
    except (URLError, TimeoutError):
        raise AIAnalysisError('Could not reach the AI provider. Try again in a moment.') from None
    except (ValueError, TypeError):
        raise AIAnalysisError('The AI provider returned an unreadable response. Try again.') from None

    try:
        choice = data['choices'][0]
        message = choice['message']
        if message.get('refusal'):
            raise AIAnalysisError('The model declined this request. Try a different review sample.')
        if choice.get('finish_reason') == 'length':
            raise AIAnalysisError('The model response was cut off. Try with fewer reviews.')
        content = message['content'].strip()
        content = content.removeprefix('```json').removeprefix('```').removesuffix('```').strip()
        themes = json.loads(content)['themes']
        if not isinstance(themes, list):
            raise ValueError
    except (KeyError, IndexError, AttributeError, TypeError, ValueError):
        raise AIAnalysisError('The model did not return the expected review analysis. Retry or select gpt-4o-mini.') from None

    by_id = {row['review_id']: row for row in rows}
    result = []
    for theme in themes:
        if not isinstance(theme, dict):
            continue
        topic, summary, ids = (theme.get(field) for field in ('topic', 'summary', 'evidence_ids'))
        if not isinstance(topic, str) or topic not in TOPICS or not isinstance(summary, str) or not isinstance(ids, list):
            continue
        evidence = [by_id[i] for i in dict.fromkeys(i for i in ids if isinstance(i, str) and i in by_id)]
        if evidence and summary.strip():
            result.append({'topic': topic, 'summary': summary, 'count': len(evidence), 'evidence': evidence})
    if themes and not result:
        raise AIAnalysisError('The model did not return usable review references. Try again with the sample reviews.')
    return result


def provider_error(status, body):
    try:
        code = json.loads(body)['error']['code']
    except (KeyError, TypeError, ValueError):
        code = None

    if status == 401:
        detail = 'OpenAI rejected the API key. Check that it is the complete OpenAI Secret Key.'
    elif status == 429 and code == 'insufficient_quota':
        detail = 'The API project is out of quota. Check API billing and usage limits.'
    elif status == 429:
        detail = 'The provider rate limit was reached. Wait a moment and retry.'
    elif status in (403, 404) or code == 'model_not_found':
        detail = 'Check that your API project can access the selected model.'
    elif status == 400:
        detail = 'The provider rejected the request. Check the model name or try gpt-4o-mini.'
    else:
        detail = 'The provider could not complete the request. Try again later.'
    return AIAnalysisError(f'HTTP {status}. {detail}')


def request_completion(url, key, payload):
    headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
    body = json.dumps(payload)
    if sys.platform == 'emscripten':
        from js import XMLHttpRequest

        request = XMLHttpRequest.new()
        request.open('POST', url, False)
        request.timeout = 45000
        for name, value in headers.items():
            request.setRequestHeader(name, value)
        request.send(body)
        if request.status != 200:
            raise provider_error(request.status, request.responseText)
        return json.loads(request.responseText)

    request = urllib.request.Request(url, data=body.encode(), headers=headers, method='POST')
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)
