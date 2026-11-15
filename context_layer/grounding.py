"""Bounded source bindings and deterministic arithmetic. No model or network calls."""
from datetime import date,timedelta
from decimal import Decimal
import re

OPERATIONS=('sum','difference','product','order_total','days_between','date_add_days')
UNITS=('cents','count','days','date')
QUOTE_SCHEMA={'type':'object','additionalProperties':False,'required':['chunk_id','quote'],
              'properties':{'chunk_id':{'type':'string','minLength':1,'maxLength':100},
                            'quote':{'type':'string','minLength':4,'maxLength':1200}}}
INPUT_SCHEMA={'type':'object','additionalProperties':False,'required':['name','chunk_id','quote','value','unit'],
              'properties':{**QUOTE_SCHEMA['properties'],'name':{'type':'string','minLength':1,'maxLength':40},
                            'value':{'anyOf':[{'type':'integer','minimum':-10**12,'maximum':10**12},{'type':'string','pattern':r'^\d{4}-\d{2}-\d{2}$'}]},
                            'unit':{'type':'string','enum':list(UNITS)}}}
CALCULATION_SCHEMA={'type':'object','additionalProperties':False,'required':['operation','subject','inputs'],
                    'properties':{'operation':{'type':'string','enum':list(OPERATIONS)},
                                  'subject':{'type':'string','minLength':1,'maxLength':100},
                                  'inputs':{'type':'array','minItems':2,'maxItems':12,'items':INPUT_SCHEMA}}}

def normalized(text):return ' '.join(text.split())

def source_quote(item,lookup):
    if not isinstance(item,dict) or not isinstance(item.get('chunk_id'),str):raise ValueError('Choose an exact returned chunk ID.')
    quote=item.get('quote')
    if not isinstance(quote,str) or not 4<=len(quote)<=1200 or not re.search(r'[A-Za-z0-9]',quote):
        raise ValueError('Provide a short source quotation, not an empty answer or punctuation.')
    source=lookup(item['chunk_id']);text=source.get('text','')
    if normalized(quote) not in normalized(text):raise ValueError('The quotation does not match the source chunk.')
    return {'chunk_id':source['chunk_id'],'document_id':source['document_id'],'quote':quote,
            'version':source.get('version'),'source':source}

def contextual_quote(bound,limit=1200):
    """Display source context so a cropped word cannot erase nearby negation."""
    source=bound['source'];full=normalized(source['text']);fragment=normalized(bound['quote'])
    if len(full)<=limit:return full
    matches=list(re.finditer(re.escape(fragment),full))
    if len(matches)!=1:raise ValueError('An ambiguous fragment needs more source context before it can be displayed.')
    match=matches[0];boundaries=[0]+[m.end() for m in re.finditer(r'[.!?]\s+',full)]
    starts=[b for b in boundaries if b<=match.start()];start=starts[-1]
    ends=[b for b in boundaries if b>=match.end()]
    if not ends and source.get('next_offset') is not None:raise ValueError('Read the next source page before displaying an incomplete sentence.')
    end=ends[0] if ends else len(full)
    if start and len(starts)>1:start=starts[-2]
    if len(full[start:end])>limit:raise ValueError('The source sentence needs a longer evidence read; do not crop its context.')
    return full[start:end].strip()

def _money_matches(quote):
    raw=[];quote=quote.replace('−','-')
    integer=r'(?:\d{1,3}(?:,\d{3})+|\d+)'
    for m in re.finditer(r'(?<![\w.,])([+-]?'+integer+r')\s*cents?\b',quote,re.I):
        raw.append((int(m[1].replace(',','')),m.start(),m.end()))
    for pattern in [r'\$\s*([+-]?'+integer+r'(?:\.\d{1,2})?)(?!\d|[.,]\d)',
                    r'(?<![\w.,])([+-]?'+integer+r'(?:\.\d{1,2})?)\s*dollars?\b']:
        for m in re.finditer(pattern,quote,re.I):raw.append((int(Decimal(m[1].replace(',',''))*100),m.start(),m.end()))
    result=[]
    for value,start,end in raw:
        left=quote[:start];right=quote[end:]
        sign=re.search(r'([+-])\s*\$?\s*$',left)
        if sign:
            # A hyphen after a number is a range/operator, not a unary sign.
            if re.search(r'\d\s*$',left[:sign.start()]):continue
            if value<0:continue # Ambiguous double sign: do not normalize it away.
            value=-value if sign[1]=='-' else value;start=sign.start()
        if re.match(r'\s*[-–—]\s*\$?\s*\d',right):continue
        opening=re.search(r'\(\s*\$?\s*$',quote[:start]);closing=re.match(r'\s*\)',right)
        if opening and closing:
            if value<0:continue
            value=-value;start=opening.start();end+=closing.end()
        result.append((value,start,end))
    return list(dict.fromkeys(result))

def _integer_matches(text,unit):
    text=text.replace('−','-');number=r'([+-]?(?:\d{1,3}(?:,\d{3})+|\d+))'
    label=r'days?' if unit=='days' else r'(?:items?|units?|pieces?|persons?|people|guests?|tickets?|copies)'
    patterns=[r'(?<![\w.,])'+number+r'\s+'+label+r'\b']
    if unit=='count':patterns.append(r'\b(?:quantity|qty|count)\s*(?:of\s+|[:=]\s*)?'+number+r'(?!\d|[.,]\d)')
    result=[]
    for pattern in patterns:
        for m in re.finditer(pattern,text,re.I):
            value=int(m[1].replace(',',''));start,end=m.span()
            sign=re.search(r'([+-])\s*$',text[:start])
            if sign:
                if re.search(r'\d\s*$',text[:sign.start()]):continue
                if value<0:continue
                value=-value if sign[1]=='-' else value;start=sign.start()
            result.append((value,start,end))
    return result

def _check_binding(bound,value,matcher):
    """A cropped quotation must not erase a sign in its original source."""
    full=normalized(bound['source']['text']);quote=normalized(bound['quote'])
    ranges=list(re.finditer(re.escape(quote),full))
    matches=matcher(full)
    for found in ranges:
        candidates=[v for v,start,end in matches if found.start()<=start and end<=found.end()]
        if value not in candidates:
            raise ValueError('The quotation omits a sign or is ambiguous in the original source. Include its full signed value and context.')

def _role_supported(bound,pattern,right_pattern=None):
    quote=normalized(bound['quote'])
    for value,start,end in _money_matches(quote):
        if value!=bound['value']:continue
        if re.search(pattern,quote[max(0,start-80):start],re.I):return True
        if right_pattern and re.match(right_pattern,quote[end:end+50],re.I):return True
    return False

def _order_context(bound,subject):
    """Conservative local guards; these are not general semantic entailment."""
    full=normalized(bound['source']['text']);quote=normalized(bound['quote'])
    wanted=re.fullmatch(r'(?:order\s+)?([A-Za-z]+\d[A-Za-z0-9_-]*)',subject,re.I)
    matcher=_money_matches if bound['unit']=='cents' else lambda text:_integer_matches(text,bound['unit'])
    positions=[(start,end) for value,start,end in matcher(quote) if value==bound['value']]
    for match in re.finditer(re.escape(quote),full):
      for relative_start,relative_end in positions:
        value_start=match.start()+relative_start;value_end=match.start()+relative_end
        # Inspect original surrounding source, even when the chosen quote
        # crops away a qualifier. Keep semicolon-separated line items apart.
        starts=[m.end() for m in re.finditer(r'[;.!?]\s+',full[:value_start])]
        start=starts[-1] if starts else 0
        after=re.search(r'[;.!?](?:\s+|$)',full[value_end:])
        end=value_end+after.end() if after else len(full)
        context=full[start:end]
        if re.search(r'\b(?:no|not|without|waived|cancell?ed|proposed|draft|estimated|if|unless|may|might|would|could|superseded)\b',context,re.I):
            raise ValueError('This order input has a negated, conditional or unconfirmed source context. Review it instead of treating it as an active amount.')
        if wanted:
            labels=list(re.finditer(r'\border\s+([A-Za-z0-9_-]*\d[A-Za-z0-9_-]*)\b',full[:value_end],re.I))
            if labels and labels[-1][1].lower()!=wanted[1].lower():
                raise ValueError('The selected input refers to a different order in the source. Quote inputs for the requested order only.')

def _date_matches(value,quote):
    try:d=date.fromisoformat(value)
    except (TypeError,ValueError):raise ValueError('Use a valid ISO date for date arithmetic.') from None
    # Explicit English names keep this parser independent of the host locale.
    months=('January','February','March','April','May','June','July','August','September','October','November','December')
    month=months[d.month-1]
    forms=[value,f'{d.day} {month} {d.year}',f'{month} {d.day}, {d.year}',f'{month} {d.day} {d.year}']
    if not any(re.search(r'(?<!\w)'+re.escape(x)+r'(?!\w)',normalized(quote),re.I) for x in forms):
        raise ValueError('The selected date is not written in the source quotation.')
    return d

def _binding(item,lookup):
    bound=source_quote(item,lookup);unit=item.get('unit');value=item.get('value');name=item.get('name')
    if not isinstance(name,str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,39}',name):raise ValueError('Use a short, distinct input name.')
    if unit not in UNITS:raise ValueError('Unsupported calculation unit.')
    quote=normalized(bound['quote'])
    if unit=='date':
        if not isinstance(value,str):raise ValueError('A date input must be an ISO date.')
        _date_matches(value,quote)
    else:
        if type(value) is not int or abs(value)>10**12:raise ValueError('Use bounded integer inputs; money is calculated in cents.')
        if unit=='cents':
            if value not in [v for v,_,_ in _money_matches(quote)]:raise ValueError('The amount and unit do not match the source quotation.')
            _check_binding(bound,value,_money_matches)
        else:
            if value not in [v for v,_,_ in _integer_matches(quote,unit)]:
                raise ValueError('The integer and unit do not match the source quotation.')
            _check_binding(bound,value,lambda text:_integer_matches(text,unit))
    return {**bound,'name':name,'value':value,'unit':unit}

def calculate_from_sources(operation,inputs,subject,lookup,related):
    """Check quoted operands and their document connection before doing exact math.

    Document links and operand labels do not establish every possible business
    interpretation. Return all selected inputs so the owner can review them.
    """
    if operation not in OPERATIONS or not isinstance(inputs,list) or not 2<=len(inputs)<=12:
        raise ValueError('Choose a supported operation with 2–12 source-backed inputs.')
    if not isinstance(subject,str) or not 3<=len(subject.strip())<=100:raise ValueError('Identify the specific order, account or other subject.')
    role_names={'order_total':('quantity','unit_price_cents','credit_cents','shipping_cents'),
                'days_between':('start','end'),'date_add_days':('start','days')}
    if operation in role_names:
        expected_names=role_names[operation];provided=[i.get('name') if isinstance(i,dict) else None for i in inputs]
        if len(provided)!=len(expected_names) or set(provided)!=set(expected_names):
            raise ValueError('For '+operation+' use exactly these original-input names: '+', '.join(expected_names)+'. Do not supply a computed subtotal or descriptive labels.')
    subject=subject.strip();bound=[_binding(i,lookup) for i in inputs]
    names={b['name']:b for b in bound}
    if len(names)!=len(bound):raise ValueError('Input names must be distinct.')
    anchor=[b for b in bound if re.search(r'(?<!\w)'+re.escape(subject)+r'(?!\w)',normalized(b['source']['text']))]
    if not anchor:
        words=subject.split();candidates=[]
        for start in range(len(words)):
            for end in range(start+1,len(words)+1):
                candidate=' '.join(words[start:end])
                if len(candidate)<3 or (end-start<2 and not re.fullmatch(r'[A-Za-z]+\d+[A-Za-z0-9_-]*',candidate)):continue
                if any(re.search(r'(?<!\w)'+re.escape(candidate)+r'(?!\w)',normalized(b['source']['text'])) for b in bound):candidates.append(candidate)
        hint=(" A literal phrase from your supplied subject is '"+max(candidates,key=len)+"'.") if candidates else ''
        raise ValueError('Copy the entity or account name verbatim from a source, not a description of the calculation.'+hint+' Keep the valid original-input names unchanged.')
    allowed={b['document_id'] for b in anchor}
    for did in list(allowed):allowed.update(x['document_id'] for x in related(did)['documents'])
    if any(b['document_id'] not in allowed for b in bound):raise ValueError('An input belongs to an unconnected document.')
    # Never silently mix explicitly different named currencies.
    currencies=set()
    for b in bound:
        if b['unit']=='cents':
            text=b['source']['text'];markers=re.findall(r'\b(?:USD|EUR|GBP|CAD|AUD|CHF|JPY|CNY|INR)\b|[€£¥₹]',text,re.I)
            currencies.update(markers)
            if '$' in text and not re.search(r'\b(?:USD|CAD|AUD)\b',text,re.I):currencies.add('UNSPECIFIED_DOLLAR')
    if len({{'€':'EUR','£':'GBP'}.get(x,x.upper()) for x in currencies})>1:raise ValueError('Currency conversion is not supported.')
    values=[b['value'] for b in bound];units=[b['unit'] for b in bound]
    if operation in ('sum','difference'):
        if len(set(units))!=1 or units[0]=='date' or (operation=='difference' and len(bound)!=2):
            raise ValueError('Add or subtract inputs with the same unit; difference takes two inputs.')
        value=sum(values) if operation=='sum' else values[0]-values[1];unit=units[0]
        formula=(' + ' if operation=='sum' else ' - ').join(map(str,values))
    elif operation=='product':
        noncount=[u for u in units if u!='count']
        if 'date' in units or len(noncount)>1:raise ValueError('A product may have only one non-count unit.')
        value=1
        for v in values:value*=v
        unit=noncount[0] if noncount else 'count';formula=' × '.join(map(str,values))
    elif operation=='order_total':
        required={'quantity','unit_price_cents','credit_cents','shipping_cents'}
        if set(names)!=required or names['quantity']['unit']!='count' or any(names[k]['unit']!='cents' for k in required-{'quantity'}):
            raise ValueError('An order total needs quantity, unit_price_cents, credit_cents and shipping_cents, with matching units.')
        if any(v<0 for v in values):raise ValueError('Order inputs must be nonnegative; credits are subtracted once.')
        if subject.lower() in ('order','account','household'):raise ValueError('Use a specific source order or account name.')
        for b in bound:_order_context(b,subject)
        roles={'credit_cents':r'\b(?:credit|discount|refund)(?:\s+(?:of|amount|is|was|total))?\s*[:=]?\s*$',
               'shipping_cents':r'\b(?:shipping|delivery)(?:\s+(?:fee|charge|cost))?(?:\s+(?:of|is|was|total))?\s*[:=]?\s*$'}
        for key,pattern in roles.items():
            if not _role_supported(names[key],pattern):raise ValueError('Bind the selected credit or shipping amount directly to its source label.')
        if not _role_supported(names['unit_price_cents'],r'\b(?:unit price|per-item price|price per (?:item|unit))(?:\s+(?:of|is|was))?\s*[:=]?\s*$',r'\s*(?:each\b|per\s+(?:item|unit)\b|/\s*(?:item|unit)\b)'):
            raise ValueError('Bind the selected price directly to each/per item/per unit or its unit-price label; a shipping fee is not a unit price.')
        q,p,c,s=[names[k]['value'] for k in ['quantity','unit_price_cents','credit_cents','shipping_cents']]
        value=q*p-c+s;unit='cents';formula=f'{q} × {p} - {c} + {s}'
    elif operation=='days_between':
        if set(names)!={'start','end'} or any(u!='date' for u in units):raise ValueError('Use start and end source dates.')
        value=(_date_matches(names['end']['value'],names['end']['quote'])-_date_matches(names['start']['value'],names['start']['quote'])).days
        unit='days';formula=names['end']['value']+' - '+names['start']['value']
    else:
        if set(names)!={'start','days'} or names['start']['unit']!='date' or names['days']['unit']!='days':raise ValueError('Use a source start date and a source day interval.')
        try:value=(_date_matches(names['start']['value'],names['start']['quote'])+timedelta(days=names['days']['value'])).isoformat()
        except (OverflowError,ValueError):raise ValueError('The calculated date is outside the supported calendar.') from None
        unit='date';formula=f"{names['start']['value']} + {names['days']['value']} days"
    if type(value) is int and abs(value)>10**15:raise ValueError('Calculated total exceeds the supported range.')
    return {'subject':subject,'operation':operation,'value':value,'unit':unit,'calculation':formula+' = '+str(value),
            'inputs':[{k:b[k] for k in ('name','value','unit','chunk_id','document_id','quote','version')} for b in bound],
            'source_bindings_checked':True,'validation_scope':'Quoted inputs, units and explicit document connections; business interpretation still needs review.'}

def render_calculation(result):
    # Render the computed integer, never a second model-generated copy of it.
    lines=[result['calculation']+' '+result['unit'],f"{result['subject']}: {result['value']} {result['unit']}."]
    for b in result['inputs']:lines.append(f"{b['name']}: {b['quote']} [{b['chunk_id']}]")
    return '\n'.join(lines)
