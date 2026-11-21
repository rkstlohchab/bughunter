from unittest.mock import Mock

import pytest
from bughunter.app import Application
from bughunter.scan_summary import markdown, outcome


def report():
    title='Content Security Policy header not observed'
    return {'discovery_enabled':True,'pages':[{'path':'/','status':200},{'path':'/products','status':200},{'path':'/swagger.json','status':404}],
        'observations':[{'kind':'configuration','title':title,'path':path,'evidence_ids':['traffic_'+str(i)]}
                        for i,path in enumerate(['/','/products','/swagger.json'])],
        'endpoints':[{'method':'GET','url':'https://fixture.test/','status':'observed'},
                     {'method':'POST','url':'https://fixture.test/cart','status':'skipped','skip_reason':'method_requires_review'}],
        'requests_sent':3,'checks':[{'outcome':'review'}],'limited':True}


def test_conclusion_groups_repeated_warnings_and_excludes_missing_pages():
    result=outcome(report())
    assert result['unique_issues']==1 and result['confirmed_vulnerabilities']==0
    assert result['issues'][0]['paths']==['/','/products']
    assert result['issues'][0]['evidence_ids']==['traffic_0','traffic_1']
    assert result['coverage']['skipped']=={'method_requires_review':1}
    text=markdown(report())
    assert text.count('Content Security Policy header not observed')==1
    assert 'Coverage is incomplete' in text and 'Not tested' in text
    assert 'traffic_' not in text and '404' not in text


def test_failed_scan_does_not_claim_complete_coverage():
    assert 'scan is failed' in markdown({},'failed')
    assert 'No exploitable vulnerability was demonstrated' in markdown({})


@pytest.fixture
def app(tmp_path):
    instance=Application(tmp_path,primary=False)
    yield instance
    instance.shutdown()


def test_scan_command_starts_once_with_visible_defaults_and_keeps_library_chat(app,monkeypatch):
    app.store.set_setting('gateway',{'verified_at':10**12})
    started=[]
    def start(**params):
        started.append(params)
        return app.store.put('work_task',{'kind':'website_audit','status':'completed','project_id':params['project_id'],'result':report()})
    monkeypatch.setattr(app.website_audit,'start',start)
    request={'message':'/scan http://127.0.0.1:8888/','request_id':'scan_fixture_001'}
    session=app.dispatch('chat.website_scan',request)
    assert session['project_id'] is None
    assert len(started)==1
    assert started[0]['discover_endpoints'] and started[0]['check_cors']
    assert started[0]['max_pages']==60 and started[0]['max_requests']==120
    project=app.store.get('project',started[0]['project_id'])
    assert project['read_only_paths']==['/','/*']
    assert app.dispatch('chat.website_scan',request)['id']==session['id']
    assert len(started)==1
    finished=app.dispatch('chat.task_result',{'id':session['id'],'task_id':session['task_id']})
    assert 'Website scan result' in finished['messages'][-1]['content']
    assert app.dispatch('chat.get',{'id':session['id']})['messages']==finished['messages']
    assert app.dispatch('chat.task_result',{'id':session['id'],'task_id':session['task_id']})['messages']==finished['messages']


def test_scan_respects_project_scope_exclusions_and_emergency_stop(app,monkeypatch):
    monkeypatch.setattr(app.tools,'gateway_start',Mock(side_effect=AssertionError('Unexpected gateway start')))
    project=app.policy.save_project({'name':'Fixture','scope':['https://fixture.test/'],
        'authorization':'local fixture','exclusions':['https://fixture.test/private']})
    with pytest.raises(ValueError):
        app.dispatch('chat.website_scan',{'project_id':project['id'],'message':'/scan https://other.test/','request_id':'scan_scope_001'})
    with pytest.raises(ValueError):
        app.dispatch('chat.website_scan',{'project_id':project['id'],'message':'/scan https://fixture.test/private','request_id':'scan_scope_002'})
    assert not app.store.list('work_task')
    app.store.set_setting('emergency_stop',True)
    with pytest.raises(ValueError,match='stopped'):
        app.dispatch('chat.website_scan',{'message':'/scan https://fixture.test/','request_id':'scan_scope_003'})


def test_new_scan_does_not_change_rules_under_an_active_worker(app):
    project=app.policy.save_project({'name':'Fixture','scope':['https://fixture.test/'],
        'authorization':'Local fixture','read_only_paths':['/public/*']})
    app.store.put('work_task',{'kind':'website_audit','status':'running','project_id':project['id']})
    with pytest.raises(ValueError,match='already running'):
        app.dispatch('chat.website_scan',{'project_id':project['id'],'message':'/scan https://fixture.test/','request_id':'scan_active_001'})
    assert app.policy.project(project['id'])['read_only_paths']==['/public/*']
