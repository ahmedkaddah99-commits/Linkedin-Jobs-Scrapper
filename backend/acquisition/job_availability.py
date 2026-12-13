"""Classify the response from one exact vacancy/application URL, retaining evidence."""
import re,json
from difflib import SequenceMatcher
from urllib.parse import urlsplit, unquote
from bs4 import BeautifulSoup

RULES_VERSION='exact_url_availability_v5'


def title_matches(expected, actual):
    clean=lambda v: re.sub(r'[^\w]+',' ',unquote(str(v)).casefold()).strip()
    a,b=clean(expected),clean(actual)
    return bool(a and b and (a in b or b in a or SequenceMatcher(None,a,b).ratio()>=.8))


def assess_response(url, final_url, status, body, title, *, calibrated=False):
    result={'state':'unverified','reason':'no_identifiable_job','http_status':status,'final_url':final_url,'extractor':'html_v1'}
    soup=BeautifulSoup(body,'html.parser')
    postings=[]
    def visit(value):
        if isinstance(value,list):
            for item in value:visit(item)
        elif isinstance(value,dict):
            types=value.get('@type') or []
            if isinstance(types,str):types=[types]
            if 'JobPosting' in types:postings.append(value)
            if '@graph' in value:visit(value['@graph'])
    for script in soup.select('script[type="application/ld+json"]'):
        try:visit(json.loads(script.string or script.get_text()))
        except (ValueError,TypeError):pass
    for el in soup(['script','style','nav','footer']):el.decompose()
    text=' '.join(soup.stripped_strings)
    if status in (401,403,407,429) or re.search(r'captcha|verify you are human|access denied|enable javascript and cookies|checking your browser|sign in to your account',text,re.I):
        return {**result,'reason':'access_blocked'}
    if status in (404,410):
        return {**result,'state':'missing' if calibrated else 'unverified','reason':'http_gone' if calibrated else 'uncalibrated_url_missing'}
    if status!=200:
        return {**result,'reason':'http_or_network_error'}
    if urlsplit(url).path.rstrip('/')!=urlsplit(final_url).path.rstrip('/') and urlsplit(final_url).path.rstrip('/') in ('','/jobs','/careers'):
        return {**result,'state':'missing' if calibrated else 'unverified','reason':'application_redirect_to_home'}
    closed=re.search(r'(?:this|the) (?:job|position|vacancy) (?:is no longer available|has been filled|has expired|is no longer accepting applications)|'
        r'(?:job|position) (?:not found|no longer available)|Diese Stelle wurde leider bereits besetzt|'
        r'(?:diese |die )?stelle (?:ist|wurde) (?:leider )?(?:bereits )?besetzt|'
        r'Die Stelle ist aktuell nicht verfügbar|keine neuen Bewerbungen angenommen|'
        r'The job you are trying to apply for has been filled|Diese Stellenanzeige ist nicht mehr verfügbar',text,re.I)
    if closed:
        return {**result,'state':'deleted','reason':'explicit_job_closure','evidence':closed.group(0)}
    for job in postings:
        job_url=str(job.get('url') or '')
        same_url=not job_url or any(unquote(job_url).rstrip('/')==unquote(candidate).rstrip('/') for candidate in (url,final_url))
        if same_url and title_matches(title,job.get('title')) and len(BeautifulSoup(str(job.get('description','')),'html.parser').get_text())>=80:
            return {**result,'state':'active','reason':'matching_structured_job_content','evidence':job['title'],'extractor':'jsonld_v1'}
    # Require this vacancy's identity and actual content, not a successful HTTP status.
    heading=soup.select_one('h1, [data-automation-id="jobPostingHeader"], [itemprop="title"]')
    identity=title_matches(title,heading.get_text(' ',strip=True) if heading else '')
    description=soup.select_one('[itemprop="description"], #job-description, .job-description, [data-automation-id="jobPostingDescription"]')
    if identity and ((description and len(description.get_text(' ',strip=True))>=80) or len(text)>=500):
        return {**result,'state':'active','reason':'matching_job_content','evidence':heading.get_text(' ',strip=True)[:250]}
    # Only a previously working extractor can establish disappearance on a healthy response.
    if calibrated and not identity and len(text)>=150 and urlsplit(final_url).hostname==urlsplit(url).hostname and not re.search(r'log.?in|sign.?in|anmelden|javascript',text,re.I):
        return {**result,'state':'missing','reason':'calibrated_job_content_missing'}
    return result


def next_state(previous, observation):
    """Require independent missing checks; a transport failure never erases evidence."""
    previous=previous or {}
    state=observation['state']
    if state=='missing' and not previous.get('last_success_at'):
        state='unverified'
    missing=(previous.get('missing_checks',0)+1) if state=='missing' else 0
    if state=='missing':state='deleted' if missing>=2 else 'unverified'
    proof=previous.get('deletion_evidence')
    if not proof and previous.get('state')=='deleted' and (previous.get('reason')=='explicit_job_closure' or previous.get('last_success_at')):
        proof={key:previous.get(key) for key in ('reason','checked_at','evidence','last_success_at','url')}
    if state=='unverified' and previous.get('state')=='deleted' and proof:state='deleted'
    if state=='deleted' and (observation['state']=='deleted' or missing>=2):
        proof={key:observation.get(key) for key in ('reason','checked_at','evidence','url')}
        proof['last_success_at']=previous.get('last_success_at')
    return {**observation,'state':state,'missing_checks':missing,
            'deletion_evidence':proof if state=='deleted' else None,
            'last_success_at':observation.get('checked_at') if state=='active' else previous.get('last_success_at')}
