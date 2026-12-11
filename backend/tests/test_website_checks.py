"""Pure detectors for the active read-only website checks."""
from bughunter.website_checks import (FORWARDED_HOST_PROBE, REDIRECT_PROBE_HOST, REFLECTION_MARKER,
                                      forwarded_host_hit, open_redirect_hit, query_param_names,
                                      redirect_param_names, reflection_hit, with_single_query)


def test_query_and_redirect_param_name_extraction():
    params = [{'name': 'q', 'in': 'query'}, {'name': 'id', 'in': 'path'}, {'name': 'next', 'in': 'query'},
              {'name': 'raw'}, {'name': 'q', 'in': 'query'}, {'bad': True}]
    assert query_param_names(params) == ['q', 'next', 'raw']  # path params and duplicates dropped, order kept
    assert redirect_param_names(params) == ['next']
    assert redirect_param_names([{'name': 'search', 'in': 'query'}]) == []


def test_with_single_query_sets_exactly_one_parameter():
    assert with_single_query('https://h.test/go', 'next', 'https://evil.test/x') == \
        'https://h.test/go?next=https%3A%2F%2Fevil.test%2Fx'


def test_open_redirect_only_fires_on_offsite_location():
    probe = 'https://' + REDIRECT_PROBE_HOST + '/x'
    assert open_redirect_hit({'status': 302, 'headers': {'Location': probe}})['where'] == 'location'
    assert open_redirect_hit({'status': 301, 'headers': {'location': '//' + REDIRECT_PROBE_HOST + '/x'}})  # scheme-relative
    assert open_redirect_hit({'status': 302, 'headers': {'location': 'https://real.test/account'}}) is None
    assert open_redirect_hit({'status': 200, 'headers': {'location': probe}}) is None  # not a redirect status


def test_reflection_detects_unencoded_marker_and_context():
    hit = reflection_hit({'headers': {'content-type': 'text/html'}, 'body': '<p>q=' + REFLECTION_MARKER + '</p>'})
    assert hit['html'] is True and REFLECTION_MARKER in hit['context']
    assert reflection_hit({'headers': {'content-type': 'application/json'}, 'body': '{"x":"' + REFLECTION_MARKER + '"}'})['html'] is False
    assert reflection_hit({'headers': {'content-type': 'text/html'}, 'body': 'nothing here'}) is None


def test_forwarded_host_reflection_in_location_or_body():
    assert forwarded_host_hit({'status': 200, 'headers': {'location': 'https://' + FORWARDED_HOST_PROBE + '/'}})['where'] == 'location'
    assert forwarded_host_hit({'headers': {}, 'body': 'canonical https://' + FORWARDED_HOST_PROBE + '/x'})['where'] == 'body'
    assert forwarded_host_hit({'headers': {}, 'body': 'no probe host here'}) is None
