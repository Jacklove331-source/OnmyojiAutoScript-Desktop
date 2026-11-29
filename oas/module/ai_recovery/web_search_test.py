"""Offline search behavior and recovery integration regressions."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from module.ai_recovery.config import AiRecoveryConfig, write_default_config
from module.ai_recovery.hardening_test import run_orchestrator
from module.ai_recovery.prompt import build_user_text
from module.ai_recovery import repair_test
from module.ai_recovery.repair_agent import RepairAgent
from module.ai_recovery.selftest import base_config, FakeAdapter, FakeClient, diagnosis
from module.ai_recovery.types import Anomaly
from module.ai_recovery.web_search import RecoveryWebSearch, public_url, MAX_RESPONSE_BYTES

ROWS=[{'title':'Built-in Exceptions — Python',
       'url':'https://docs.python.org/3/library/exceptions.html',
       'snippet':'ZeroDivisionError is raised when division by zero occurs.'}]


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='oas_recovery_search_')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.cfg=base_config(web_search={'enabled':True})
        self.clock=100000.0
        env=patch.dict(os.environ,{key:'' for key in ('BOCHA_API_KEY','TAVILY_API_KEY','SERPER_API_KEY')})
        env.start();self.addCleanup(env.stop)

    def service(self,**kwargs):
        return RecoveryWebSearch(self.cfg,root=self.root,search_config=kwargs.pop('search_config',{}),
                                 clock=lambda:self.clock,**kwargs)

    def test_defaults_and_config_boundaries(self):
        self.assertTrue(AiRecoveryConfig().web_search.enabled)
        cfg=AiRecoveryConfig.from_dict({'web_search':{'enabled':False,'timeout_s':900,'max_results':200,
                                                     'cache_hours':-10,'max_queries':0}})
        self.assertFalse(cfg.web_search.enabled)
        self.assertEqual((cfg.web_search.timeout_s,cfg.web_search.max_results,cfg.web_search.cache_hours,cfg.web_search.max_queries),(15,6,0,1))
        self.assertEqual(cfg.public_dict()['web_search']['enabled'],False)

    def test_default_config_file_includes_switch_without_overwriting(self):
        target=self.root/'default.yaml';write_default_config(target)
        import yaml
        self.assertTrue(yaml.safe_load(target.read_text(encoding='utf-8'))['web_search']['enabled'])
        target.write_text('existing: true',encoding='utf-8')
        write_default_config(target)
        self.assertEqual(target.read_text(encoding='utf-8'),'existing: true')

    def test_disabled_search_never_contacts_network(self):
        self.cfg.web_search.enabled=False
        with patch.object(RecoveryWebSearch,'_request') as request:
            self.assertEqual(self.service().search('Python ZeroDivisionError')['status'],'disabled')
        request.assert_not_called()

    def test_short_query_never_contacts_network(self):
        with patch.object(RecoveryWebSearch,'_request') as request:
            self.assertEqual(self.service().search('x')['status'],'empty_query')
        request.assert_not_called()

    def test_source_code_and_full_tracebacks_cannot_be_search_queries(self):
        with patch.object(RecoveryWebSearch,'_request') as request:
            for query in ('def private_source(password): return "SECRET"',
                          'Traceback (most recent call last): secret', 'first line\nprivate second line', 'x'*401):
                result=self.service().search(query)
                self.assertEqual(result['status'],'unsafe_query')
                self.assertEqual(result['query'],'')
        request.assert_not_called()

    def test_search_results_prioritize_primary_sources_and_deduplicate(self):
        rows=[{'title':'Other','url':'https://example.com/post','snippet':'ZeroDivisionError reference'},*ROWS,
              dict(ROWS[0],url=ROWS[0]['url']+'?token=secret#section'),
              {'url':'http://127.0.0.1/config'}, {'url':'file:///C:/private'},
              {'url':'https://user:pass@example.com/secret'}]
        with patch.object(RecoveryWebSearch,'_request',return_value=rows):
            result=self.service().search('Python ZeroDivisionError')
        self.assertEqual(len(result['items']),2)
        self.assertEqual(result['items'][0]['url'],ROWS[0]['url'])
        self.assertTrue(result['items'][0]['primary'])
        self.assertTrue(result['untrusted'])

    def test_public_links_exclude_local_and_authenticated_targets(self):
        for url in ('http://localhost/x','http://10.0.0.1/','http://[::1]/','http://oas.internal/x',
                    'https://intranet/x','javascript:alert(1)','https://u:p@example.com/x'):
            self.assertEqual(public_url(url),'',url)

    def test_query_and_results_remove_keys_accounts_and_local_paths(self):
        self.cfg.api_key='sk-live-secret-abcdefghijk'
        search=self.service(search_config={'search_provider':'tavily','search_api_key':'tvly-private-search-secret'})
        query='Python error '+self.cfg.api_key+' tvly-private-search-secret test C:\\Users\\bob\\private.py 127.0.0.1 cookie=private_cookie'
        rows=[dict(ROWS[0],snippet=query)]
        with patch.object(search,'_request',return_value=rows) as request:
            result=search.search(query)
        sent=request.call_args[0][1]
        stored=json.dumps(result)+''.join(path.read_text(encoding='utf-8') for path in search.root.glob('*.json'))
        for secret in (self.cfg.api_key,'tvly-private-search-secret','private_cookie','bob','127.0.0.1'):
            self.assertNotIn(secret,sent)
            self.assertNotIn(secret,stored)
        self.assertNotIn(' test ',sent)

    def test_fault_query_uses_error_class_instead_of_private_traceback(self):
        context={'task':'Dummy','error':'ZeroDivisionError in C:\\Users\\private-user\\secret.py with private message'}
        query=self.service().fault_query(context)
        self.assertIn('ZeroDivisionError',query)
        self.assertNotIn('private',query)

    def test_persistent_cache_reuses_results_across_instances(self):
        with patch.object(RecoveryWebSearch,'_request',return_value=ROWS) as request:
            self.service().search('Python ZeroDivisionError')
            self.clock+=10
            result=self.service().search('Python ZeroDivisionError')
        self.assertEqual(request.call_count,1)
        self.assertTrue(result['from_cache'])

    def test_expired_cache_refreshes(self):
        with patch.object(RecoveryWebSearch,'_request',return_value=ROWS) as request:
            self.service().search('Python ZeroDivisionError')
            self.clock+=86401
            self.service().search('Python ZeroDivisionError')
        self.assertEqual(request.call_count,2)

    def test_outage_keeps_stale_cached_evidence(self):
        with patch.object(RecoveryWebSearch,'_request',return_value=ROWS):
            self.service().search('Python ZeroDivisionError')
        self.clock+=86401
        with patch.object(RecoveryWebSearch,'_request',side_effect=TimeoutError):
            result=self.service().search('Python ZeroDivisionError')
        self.assertTrue(result['stale'])
        self.assertEqual(result['items'][0]['url'],ROWS[0]['url'])

    def test_timeout_returns_no_raw_exception_and_negatively_caches(self):
        with patch.object(RecoveryWebSearch,'_request',side_effect=TimeoutError('Bearer do-not-leak')) as request:
            first=self.service().search('Python ZeroDivisionError')
            second=self.service().search('Python ZeroDivisionError')
        self.assertEqual(first['status'],'unavailable')
        self.assertTrue(second['from_cache'])
        self.assertEqual(request.call_count,3)
        self.assertNotIn('do-not-leak',json.dumps(second))

    def test_unrelated_results_are_rejected_instead_of_sent_to_ai(self):
        rows=[{'title':'Python home','url':'https://www.python.org/','snippet':'Welcome to Python'}]
        with patch.object(RecoveryWebSearch,'_request',return_value=rows):
            result=self.service().search('Python ZeroDivisionError')
        self.assertEqual(result['items'],[])
        self.assertEqual(result['status'],'unavailable')

    def test_python_exception_fallback_reads_the_actual_official_section(self):
        document='<dl><dt id="ZeroDivisionError">ZeroDivisionError</dt><dd>Raised when division is by zero.</dd></dl>'
        search=self.service()
        with patch.object(search,'_read',return_value=document) as read:
            rows=search._request('python_docs','Python ZeroDivisionError')
        self.assertIn('docs.python.org/3.10/library/exceptions.html',read.call_args.args[0].full_url)
        self.assertIn('division is by zero',rows[0]['snippet'])
        self.assertEqual(search._request('python_docs','InventedCustomError'),[])

    def test_provider_failure_falls_back_to_public_search(self):
        search=self.service(search_config={'search_provider':'tavily','search_api_key':'tvly-fixture-key'})
        with patch.object(search,'_request',side_effect=[TimeoutError,ROWS]) as request:
            result=search.search('Python ZeroDivisionError')
        self.assertEqual([call.args[0] for call in request.call_args_list],['tavily','bing'])
        self.assertEqual(result['provider'],'bing')

    def test_repeated_queries_do_not_repeat_network_and_new_queries_are_limited(self):
        search=self.service()
        rows=[dict(ROWS[0],snippet='ZeroDivisionError and IndexError documentation')]
        with patch.object(search,'_request',return_value=rows) as request:
            search.search('Python ZeroDivisionError')
            search.search('Python ZeroDivisionError')
            search.search('Python IndexError')
            third=search.search('Python AttributeError')
        self.assertEqual(request.call_count,2)
        self.assertEqual(third['status'],'query_limit')

    def test_cache_corruption_does_not_prevent_search(self):
        with patch.object(RecoveryWebSearch,'_request',return_value=ROWS):
            search=self.service();search.search('Python ZeroDivisionError')
            path=next(search.root.glob('*.json'))
            value=json.loads(path.read_text(encoding='utf-8'));value.update(fetched_at={},items=123)
            path.write_text(json.dumps(value),encoding='utf-8')
            result=self.service().search('Python ZeroDivisionError')
        self.assertEqual(result['status'],'ok')

    def test_cache_write_failure_does_not_discard_results(self):
        self.root.joinpath('web_search').write_text('blocked',encoding='utf-8')
        with patch.object(RecoveryWebSearch,'_request',return_value=ROWS):
            self.assertEqual(self.service().search('Python ZeroDivisionError')['status'],'ok')

    def test_response_size_is_bounded(self):
        response=Mock();response.read.return_value=b'x'*(MAX_RESPONSE_BYTES+1)
        context=Mock();context.__enter__=Mock(return_value=response);context.__exit__=Mock(return_value=False)
        with patch('urllib.request.urlopen',return_value=context),self.assertRaises(ValueError):
            self.service()._read(Mock())

    def test_bing_rss_uses_sanitized_query_and_timeout(self):
        xml='<rss><channel><item><title>Python</title><link>https://docs.python.org/3/</link><description>Reference</description></item></channel></rss>'
        with patch.object(RecoveryWebSearch,'_read',return_value=xml) as read:
            result=self.service()._request('bing','Python ZeroDivisionError')
        self.assertIn('format=rss',read.call_args.args[0].full_url)
        self.assertEqual(result[0]['url'],'https://docs.python.org/3/')

    def test_official_providers_receive_their_documented_headers_and_fields(self):
        for provider,payload in (
            ('tavily',{'results':[{'title':'Docs','url':ROWS[0]['url'],'content':'Documentation'}]}),
            ('bocha',{'data':{'webPages':{'value':[{'name':'Docs','url':ROWS[0]['url'],'summary':'Documentation'}]}}}),
            ('serper',{'organic':[{'title':'Docs','link':ROWS[0]['url'],'snippet':'Documentation'}]})):
            with self.subTest(provider=provider):
                search=self.service(search_config={'search_provider':provider,'search_api_key':'search-fixture-key'})
                with patch.object(search,'_read',return_value=json.dumps(payload)) as read:
                    rows=search._request(provider,'Python ZeroDivisionError')
                request=read.call_args.args[0]
                self.assertEqual(rows[0]['url'],ROWS[0]['url'])
                self.assertNotIn('search-fixture-key',request.full_url)
                body=json.loads(request.data)
                self.assertEqual(body.get('query') or body.get('q'),'Python ZeroDivisionError')
                self.assertIn('search-fixture-key',str(request.headers))

    def test_citations_reach_visual_model_prompt_and_remain_untrusted(self):
        with patch.object(RecoveryWebSearch,'_request',return_value=ROWS):
            evidence=self.service().search('Python ZeroDivisionError')
        text=build_user_text({'web_search':evidence})
        self.assertIn(ROWS[0]['url'],text)
        self.assertIn('"untrusted":true',text)

    def test_visual_recovery_retrieves_evidence_before_model_call(self):
        cfg=base_config(mode='observe',web_search={'enabled':True})
        client=FakeClient(diagnosis())
        recovery,_=run_orchestrator(cfg,FakeAdapter(),client,self.root)
        with patch.object(RecoveryWebSearch,'_request',return_value=ROWS) as request:
            recovery.handle(Anomaly(type='unknown_page',task='Dummy',detail='ZeroDivisionError'))
        self.assertEqual(request.call_count,1)
        self.assertEqual(client.contexts[0]['web_search']['items'][0]['url'],ROWS[0]['url'])
        self.assertTrue(list(self.root.rglob('web_search.json')))

    def test_visual_recovery_still_calls_ai_when_search_is_offline(self):
        cfg=base_config(mode='observe',web_search={'enabled':True})
        client=FakeClient(diagnosis())
        recovery,_=run_orchestrator(cfg,FakeAdapter(),client,self.root)
        with patch.object(RecoveryWebSearch,'_request',side_effect=TimeoutError):
            result=recovery.handle(Anomaly(type='unknown_page',task='Dummy'))
        self.assertTrue(result.ai_called)
        self.assertEqual(client.contexts[0]['web_search']['status'],'unavailable')

    def test_local_recovery_and_exhausted_budget_do_not_search(self):
        cfg=base_config(web_search={'enabled':True})
        recovery,_=run_orchestrator(cfg,FakeAdapter(local_ok=True),FakeClient(diagnosis()),self.root)
        with patch.object(RecoveryWebSearch,'_request') as request:
            recovery.handle(Anomaly(type='adb_offline',task='Dummy'))
        request.assert_not_called()
        cfg.budget.per_incident_calls=0
        recovery,_=run_orchestrator(cfg,FakeAdapter(),FakeClient(diagnosis()),self.root/'budget')
        with patch.object(RecoveryWebSearch,'_request') as request:
            recovery.handle(Anomaly(type='unknown_page',task='Dummy'))
        request.assert_not_called()


class CodeSearchTests(unittest.TestCase):
    def setUp(self):
        self.fixture=repair_test.RepairTests(methodName='runTest')
        self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.fixture.cfg.web_search.enabled=True

    def run_repair(self,search_calls=False):
        f=self.fixture
        job=f.store.enqueue('oas1',f.payload);job=f.store.claim_next('oas1',2)
        responses=[]
        if search_calls:
            call={'id':'search','type':'function','function':{'name':'search_web',
                  'arguments':json.dumps({'query':'Python division by zero official documentation'})}}
            responses.append(f.response(None,[call],'tool_calls'))
        responses.append(f.response(None,f.repair_tool_calls(),'tool_calls'))
        client=repair_test.StubClient(f.cfg,responses)
        manifest=RepairAgent(f.cfg,f.store,f.repo,client=client).run(job)
        return manifest,client,f.store.get(job['id'])

    def test_code_model_can_search_and_then_prove_a_valid_patch(self):
        with patch.object(RecoveryWebSearch,'_request',return_value=ROWS):
            manifest,client,job=self.run_repair(search_calls=True)
        self.assertTrue(manifest['test']['passed'])
        self.assertEqual(job['status'],'ready')
        self.assertIn(ROWS[0]['url'],client.sent[0]['messages'][1]['content'])
        tools=[message for message in client.sent[1]['messages'] if message['role']=='tool']
        self.assertIn(ROWS[0]['url'],tools[0]['content'])
        self.assertTrue((Path(job['artifact'])/'web_search.json').is_file())
        self.assertIn('search_web',(Path(job['artifact'])/'tools.json').read_text(encoding='utf-8'))

    def test_offline_search_does_not_block_a_proven_code_repair(self):
        with patch.object(RecoveryWebSearch,'_request',side_effect=TimeoutError):
            manifest,client,job=self.run_repair()
        self.assertTrue(manifest['test']['passed'])
        self.assertEqual(job['status'],'ready')
        self.assertIn('unavailable',client.sent[0]['messages'][1]['content'])


if __name__=='__main__':
    unittest.main()
