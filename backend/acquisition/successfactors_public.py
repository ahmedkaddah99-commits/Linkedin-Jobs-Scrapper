"""Public SuccessFactors search pages: preserve UI scope and vacancy content."""
from __future__ import annotations

import ast
import json
import re
from html import unescape
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup


def is_search(html: str, url: str) -> bool:
    path = urlsplit(url).path
    return bool(re.search(r'/(?:search|go)(?:/|$)', path, re.I)
                and re.search(r'rmkcdn\.successfactors|/platform/js/j2w/|jobs2web\.com', html, re.I))


def app_params(html: str) -> dict | None:
    match = re.search(r'\bvar\s+appParams\s*=\s*\{(.*?)\}\s*;', html, re.S)
    if not match:
        return None
    values = {}
    for key, literal in re.findall(r'''(\w+)\s*:\s*("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')''', match[1]):
        values[key] = ast.literal_eval(literal)
    required = {'locale', 'keywords', 'location', 'categoryId', 'brand', 'facetFilters'}
    if not required.issubset(values):
        raise ValueError('successfactors_incomplete_ui_search_parameters')
    # The deployed React widget normalizes appParams before POSTing. The older
    # legacy helper's sortBy="recent" is not the current UI contract (""/date).
    # Empty categoryId strings produce HTML errors; the UI sends numeric zero.
    result = {key: values[key] for key in required}
    result['categoryId'] = int(result['categoryId'] or '0')
    result['facetFilters'] = json.loads(result['facetFilters']) if result['facetFilters'] else {}
    if not isinstance(result['facetFilters'], dict):raise ValueError('successfactors_invalid_ui_facets')
    result['skills'] = []
    result['sortBy'] = values.get('sortBy', '')
    return result


def classic_page(html: str, url: str) -> tuple[int | None, dict[str, dict], str]:
    soup = BeautifulSoup(html, 'lxml')
    label = soup.select_one('.paginationLabel')
    numbers = label.select('b') if label else []
    if numbers:
        total = int(re.sub(r'\D', '', numbers[-1].get_text()))
    elif label:
        found = re.findall(r'\d[\d.,\s]*', label.get_text(' ', strip=True))
        total = int(re.sub(r'\D', '', found[-1])) if found else 0
    else:
        total = None
    result = {}
    for link in soup.select('a.jobTitle-link[href], .jobTitle a[href]'):
        target = urljoin(url, unescape(link['href']))
        p = urlsplit(target)
        if not re.search(r'/job/', p.path, re.I):
            continue
        if p.hostname != urlsplit(url).hostname:
            raise ValueError('successfactors_external_listing_url')
        uid = re.search(r'/(\d+)(?:-[\w-]+)?/?$', p.path)
        if not uid:
            raise ValueError('successfactors_missing_listing_id')
        result[uid[1]] = {'id': uid[1], 'title': link.get_text(' ', strip=True),
                          'url': urlunsplit((p.scheme, p.netloc, p.path, p.query, ''))}
    # Only the same category/brand path and cursor are allowed. The request is
    # rebuilt from the original URL, retaining its full repeated query values.
    next_url = ''
    original=urlsplit(url)
    category=re.search(r'(/go/[^/]+/\d+/)(\d+/?)?$',original.path)
    base_path=original.path[:category.start()]+category[1] if category else original.path
    current = int(dict(parse_qsl(original.query)).get('startrow', (category[2] or '0').strip('/') if category else '0'))
    next_offset=None
    for link in soup.select('.pagination a[href], .pagination-bottom a[href], a[rel="next"][href]'):
        candidate = urlsplit(urljoin(url, unescape(link['href'])))
        query = dict(parse_qsl(candidate.query))
        offset=None
        if candidate.hostname != original.hostname:continue
        if candidate.path==original.path and query.get('startrow','').isdigit():
            offset=int(query['startrow']);cursor_in_path=False
        elif category and candidate.path.startswith(base_path) and re.fullmatch(r'\d+/?',candidate.path[len(base_path):]):
            offset=int(candidate.path[len(base_path):].strip('/'));cursor_in_path=True
        if offset is not None and offset>current and (next_offset is None or offset<next_offset):
            params=[(k,v) for k,v in parse_qsl(original.query,keep_blank_values=True) if k!='startrow']
            path=base_path+str(offset)+'/' if cursor_in_path else original.path
            if not cursor_in_path:params.append(('startrow',str(offset)))
            next_url=urlunsplit((original.scheme,original.netloc,path,urlencode(params),''));next_offset=offset
    return total, result, next_url


def api_listings(payload: dict, base: str, locale: str, *, classic: bool = False, branded_host: bool = False) -> tuple[int, dict[str, dict]]:
    if not isinstance(payload.get('totalJobs'), int) or not isinstance(payload.get('jobSearchResult'), list):
        raise ValueError('successfactors_invalid_public_search_response')
    items = {}
    for wrapped in payload['jobSearchResult']:
        item = wrapped['response']
        uid = str(item['id'])
        if not uid.isdigit():
            raise ValueError('successfactors_invalid_job_id')
        supported = item.get('supportedLocales') or [locale]
        chosen_locale = locale if locale in supported else supported[0]
        if not re.fullmatch(r'[a-z]{2}_[A-Z]{2}', chosen_locale):
            raise ValueError('successfactors_invalid_job_locale')
        slug = item.get('unifiedUrlTitle') or item.get('urlTitle') or quote(item['unifiedStandardTitle'], safe='')
        if any(c in slug for c in ['/', '?', '#']):
            slug = quote(item['unifiedStandardTitle'], safe='')
        brand=item.get('brandUrl') or ''
        if brand and (brand in {'.','..'} or any(c in brand for c in ['/', '?', '#'])):
            raise ValueError('successfactors_invalid_brand_path')
        prefix='/'+quote(brand,safe='') if brand and not branded_host else ''
        suffix=uid if classic else uid+'-'+chosen_locale
        target = urljoin(base, prefix+'/job/' + unescape(slug) + '/' + suffix)
        items[uid] = {'id': uid, 'title': item['unifiedStandardTitle'], 'url': target, 'listing': item}
    return payload['totalJobs'], items


def detail(html: str, url: str, expected_id: str = '') -> dict | None:
    """Read full vacancy blocks; introductory microdata alone is insufficient."""
    soup = BeautifulSoup(html, 'lxml')
    if not re.search(r'rmkcdn\.successfactors|/platform/js/j2w/|jobs2web\.com', html, re.I):
        return None
    match = re.search(r'/(\d+)(?:-[\w-]+)?/?$', urlsplit(url).path)
    if not match or (expected_id and match[1] != expected_id):
        return None
    title = soup.select_one('[data-careersite-propertyid="title"], [itemprop="title"]')
    if not title:
        titles=soup.select('.joblayouttoken h1')
        title=titles[-1] if titles else soup.select_one('title') or soup.select_one('h1')
    apply = soup.select_one('a[href*="/talentcommunity/apply/"]')
    if not title or not apply or f'/apply/{match[1]}/' not in apply['href']:
        return None
    tokens = {}
    description_blocks = []
    # Modern Job Profile Builder uses labelled layout tokens. The meaningful
    # duties/profile block often has no itemprop at all, unlike its brand intro.
    for block in soup.select('.joblayouttoken'):
        value = block.get_text(' ', strip=True)
        heading, separator, content = value.partition(':')
        if separator:
            key = heading.strip().casefold()
            tokens[key] = content.strip()
            if key in {'job description', 'job description header', 'job description footer',
                       'stellenbeschreibung', 'stellenbeschreibung kopfzeile', 'stellenbeschreibung fußzeile'}:
                description_blocks.append(str(block))
    classic_blocks=[str(n) for n in soup.select('.jobdescription') if n.get_text(' ',strip=True)]
    if classic_blocks:
        description_blocks=classic_blocks
    elif not description_blocks or not any(len(tokens.get(key, '')) >= 80 for key in {'job description', 'stellenbeschreibung'}):
        slots=soup.select('.joblayouttoken [itemprop="description"]')
        blocks=[n for n in slots if n.get_text(' ',strip=True)]
        main_slot=len(slots)>=2 and len(slots[1].get_text(' ',strip=True))>=80
        full_semantic=any(len(n.select('li'))>=2 or len(n.select('h1,h2,h3,h4'))>=2
                          or re.search(r'responsibilit|qualifications|(?:deine|ihre) (?:aufgaben|rolle)|stellenbeschreibung',n.get_text(' ',strip=True),re.I)
                          for n in blocks)
        if not main_slot and not full_semantic:return None
        description_blocks=[str(n) for n in blocks]
    body = '\n'.join(description_blocks)
    if len(BeautifulSoup(body, 'lxml').get_text(' ', strip=True)) < 150:
        return None
    def token(prop, *labels):
        node = soup.select_one('[data-careersite-propertyid="' + prop + '"]')
        if node:
            value = node.get_text(' ', strip=True)
            return value if len(value) <= 250 else ''
        return next((tokens[label] for label in labels if tokens.get(label) and len(tokens[label])<=250), '')
    country = token('country', 'country', 'land', 'country/region', 'land/region')
    city = token('city', 'city', 'stadt', 'posting location', 'standort', 'job location')
    company = token('company', 'company', 'unternehmen', 'company name')
    # Some profile templates put several labelled values in one short block.
    for block in soup.select('.joblayouttoken'):
        value=block.get_text(' ',strip=True)
        if len(value)>250:continue
        pairs=re.findall(r'(Unternehmen|Company|Standort|Location|Land|Country|Marke|Brand|Vertragstyp|Arbeitszeit)\s*:\s*(.*?)(?=\s+(?:Unternehmen|Company|Standort|Location|Land|Country|Marke|Brand|Vertragstyp|Arbeitszeit)\s*:|$)',value,re.I)
        for label,content in pairs:
            if label.casefold() in {'land','country'}:country=country or content.strip()
            if label.casefold() in {'unternehmen','company'} and len(pairs)>1:company=content.strip()
            if label.casefold() in {'standort','location'} and len(pairs)>1:city=content.strip()
    # Classic templates frequently put the country inside an explicit location
    # string or custom metadata field, rather than addressCountry microdata.
    metadata = soup.select('[data-careersite-propertyid]:not([data-careersite-propertyid="description"]), meta[itemprop="jobLocation"], meta[itemprop="streetAddress"], meta[itemprop="addressCountry"], .joblayouttoken')
    location = token('location')
    for node in metadata:
        value = node.get('content') or node.get_text(' ', strip=True)
        if len(value)>250:continue
        if not country and (value.strip().casefold() in {'de', 'deu', 'germany', 'deutschland'}
                            or re.search(r'(?:^|[,;])\s*(?:Germany|Deutschland|DEU|DE)\s*(?:[,;]|$)',value)):
            country = 'DE'
        if not location and node.get('itemprop') in {'jobLocation','streetAddress'}:location=value
    if not city and location:city=location
    employer = soup.select_one('meta[itemprop="hiringOrganization"][content]')
    if not company and employer and employer['content'].casefold() not in {'apply now!', 'apply now', 'jetzt bewerben'}:
        company = employer['content']
    # Classic boards expose metadata via microdata or JS props even when the
    # visible template omits their country labels. Accept only explicit fields.
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            schemas = json.loads(script.get_text())
        except (ValueError, TypeError):
            continue
        for raw in schemas if isinstance(schemas, list) else [schemas]:
            if not isinstance(raw, dict) or raw.get('@type') != 'JobPosting':continue
            locations = raw.get('jobLocation') or {}
            if isinstance(locations, list):locations = locations[0] if len(locations) == 1 else {}
            address = locations.get('address') or {}
            country = country or address.get('addressCountry', '')
            city = city or address.get('addressLocality', '')
            company = company or (raw.get('hiringOrganization') or {}).get('name', '')
    if isinstance(country, dict):country = country.get('name') or country.get('identifier') or ''
    value = title.get_text(' ', strip=True)
    value = re.sub(r'^(?:Job Title|Stellenbezeichnung|Jobtitel|Bezeichnung)\s*:\s*', '', value, flags=re.I)
    value = re.sub(r'\s+(?:Job Details|Stellendetails)\s*\|.*$', '', value, flags=re.I)
    return {'@type': 'JobPosting', 'title': value, 'url': url, 'identifier': match[1],
            'description': body, 'applicationUrl': urljoin(url, apply['href']),
            'hiringOrganization': {'name': company},
            'jobLocation': {'address': {'addressCountry': country, 'addressLocality': city}},
            'datePosted': token('date', 'posting start date', 'veröffentlichungsdatum'),
            'employmentType': token('employmentType', 'job type', 'vertragsart')}


def with_listing_metadata(raw: dict, listing: dict) -> dict:
    """Fill only fields explicitly present in the matching source record."""
    raw={**raw,'jobLocation':{'address':dict(raw.get('jobLocation',{}).get('address',{}))}}
    address=raw['jobLocation']['address'];locations=listing.get('jobLocationShort') or []
    if not locations:
        locations=[n.get('value','') for n in listing.get('jobLocationShortWithCoordinates',[]) if isinstance(n,dict)]
    if not isinstance(locations,list):locations=[locations]
    location=''
    for value in locations:
        value=BeautifulSoup(str(value),'lxml').get_text(' ',strip=True)
        if re.search(r'(?:^|[,;])\s*(?:Germany|Deutschland|DEU|DE)\s*(?:[,;]|$)',value):
            if not address.get('addressCountry'):address['addressCountry']='DE'
            location=value;break
    if not address.get('addressLocality') and location:address['addressLocality']=location
    if re.fullmatch(r'(?:DEU|(?:Germany|Deutschland)(?:\s*\(DE\))?)',str(address.get('addressCountry','')),re.I):
        address['addressCountry']='DE'
    legal=listing.get('legalEntity_obj') or []
    if not raw.get('hiringOrganization',{}).get('name') and isinstance(legal,list) and len(legal)==1:
        raw['hiringOrganization']={'name':legal[0]}
    return raw
