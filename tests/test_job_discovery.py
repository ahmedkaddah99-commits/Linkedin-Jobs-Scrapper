from unittest.mock import patch

import pytest

from backend.application.job_discovery import interpret_search


def test_search_interpretation_cannot_inject_internal_filters_or_invent_pay():
    result = {'role':['Product Manager','Invented role'],'country':'Germany','location':'Invented City','workArrangement':['remote','internal_enum'],'salaryMin':999999,'salaryCurrency':'EUR','sql':'ignore','unhandled':['Visa eligibility needs review']}
    with patch('backend.application.job_discovery.ask_json',return_value=result):
        output = interpret_search('Remote Product Manager in Germany paying above €80k')
    assert output['filters']['role'] == ['Product Manager']
    assert output['filters']['workArrangement'] == ['remote']
    assert 'location' not in output['filters']
    assert 'salaryMin' not in output['filters']
    assert 'sql' not in output['filters']
    assert output['requires_review'] is True


def test_explicit_salary_is_normalized_without_guessed_currency():
    result = {'role':['Product Manager'],'salaryMin':80000,'salaryCurrency':'EUR'}
    with patch('backend.application.job_discovery.ask_json',return_value=result):
        assert interpret_search('Product manager above €80k')['filters']['salaryMin'] == 80000
        assert 'salaryMin' not in interpret_search('Product manager above 80k')['filters']


def test_invalid_prompt_does_not_contact_provider():
    with patch('backend.application.job_discovery.ask_json') as provider:
        with pytest.raises(ValueError): interpret_search('x'*2001)
        provider.assert_not_called()
