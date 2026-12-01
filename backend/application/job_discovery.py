"""Translate a search request into reviewable existing filter fields."""
import json
from pathlib import Path
import re

from backend.profiles.job_cv_customization import ask_json

DOMAIN = Path(__file__).resolve().parents[1] / 'domain'


def interpret_search(prompt):
    if not isinstance(prompt,str) or not 3 <= len(prompt.strip()) <= 2000:
        raise ValueError('Describe your ideal role in 3 to 2,000 characters.')
    taxonomy = json.loads((DOMAIN/'job_function_taxonomy.json').read_text(encoding='utf-8'))
    roles = sorted({role for categories in taxonomy.values() for group in categories.values() for role in group})
    choices = json.loads((DOMAIN/'job_filter_choices.json').read_text(encoding='utf-8'))
    countries = json.loads((DOMAIN/'job_filter_countries.json').read_text(encoding='utf-8'))
    result = ask_json('''Interpret the candidate's job-search request, using only explicitly requested criteria. No defaults, guesses or profile inference. Return JSON {role:[exact allowed role names],country:exact allowed country name or empty,location:explicit city/region phrase or empty,workArrangement:[allowed values],employmentType:[allowed values],experienceLevel:[allowed values],datePosted:allowed value or empty,salaryMin:number or null,salaryCurrency:explicit ISO currency or empty,unhandled:[requested constraints not represented]}. No extra fields. Match equivalent job-title wording to supplied role names; never manufacture role names. Country and city are separate. Annual salary only; unsupported pay periods go in unhandled. The result will be reviewed before searching.''', {'request':prompt,'allowed_roles':roles,'allowed_choices':choices,'allowed_countries':list(countries)})
    filters = {'role':[role for role in result.get('role',[]) if isinstance(role,str) and role in roles]}
    country = result.get('country')
    if country in countries: filters['country'] = country
    location = result.get('location')
    if isinstance(location,str) and location.strip() and location.casefold() in prompt.casefold(): filters['location'] = location[:200]
    for field in ('workArrangement','employmentType','experienceLevel'):
        values = result.get(field,[])
        if isinstance(values,list): filters[field] = [v for v in values if v in {item[0] for item in choices[field]}]
    if result.get('datePosted') in {item[0] for item in choices['datePosted']}: filters['datePosted'] = result['datePosted']
    salary, currency = result.get('salaryMin'), result.get('salaryCurrency')
    amounts = set()
    for match in re.finditer(r'(\d+(?:[.,]\d+)?)\s*([kKmM]?)',prompt):
        amounts.add(float(match[1].replace(',','')) * (1000 if match[2].lower() == 'k' else 1000000 if match[2].lower() == 'm' else 1))
    explicit_currency = {'USD':bool(re.search(r'\bUSD\b|\$',prompt,re.I)), 'EUR':bool(re.search(r'\bEUR\b|€',prompt,re.I)), 'GBP':bool(re.search(r'\bGBP\b|£',prompt,re.I))}
    if isinstance(salary,(int,float)) and not isinstance(salary,bool) and salary in amounts and 0 <= salary <= 10000000 and explicit_currency.get(currency):
        filters.update(salaryMin=salary,salaryCurrency=currency)
    unhandled = result.get('unhandled',[])
    return {'filters':filters,'unhandled':[v[:300] for v in unhandled[:10] if isinstance(v,str)] if isinstance(unhandled,list) else [],'requires_review':True}
