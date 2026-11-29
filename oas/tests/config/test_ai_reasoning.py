"""Reasoning choices are durable and reach each actual provider request."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import MagicMock,patch

from fastapi import HTTPException,Response
import yaml
from module.ai_recovery import repair_test
from module.ai_recovery.config import AiRecoveryConfig,load_config
from module.ai_recovery.budget import BudgetGuard
from module.ai_recovery.reasoning import completion_limit
from module.ai_recovery.repair_agent import RepairAgent
from module.ai_recovery.selftest import base_config
from module.lineup import deepseek
from module.server import ai_router


class ReasoningTests(unittest.TestCase):
    def test_new_settings_start_enabled_and_high(self):
        config=AiRecoveryConfig()
        self.assertEqual((config.api.thinking,config.api.reasoning_effort),('enabled','high'))
        self.assertEqual((config.code_repair.thinking,config.code_repair.reasoning_effort),('enabled','high'))
        with patch.object(ai_router,'load_config',return_value=config),patch.object(ai_router,'_read_deepseek_json',return_value={}):
            values=ai_router._read_unified_ai_config()
        for prefix in ('','code_repair_','lineup_'):
            self.assertTrue(values[prefix+'thinking_enabled'])
            self.assertEqual(values[prefix+'reasoning_effort'],'high')

    def test_config_normalizes_invalid_effort_and_modes(self):
        config=AiRecoveryConfig.from_dict({'api':{'thinking':'bad','reasoning_effort':'bad'},
                                          'code_repair':{'thinking':False,'reasoning_effort':'max'}})
        self.assertEqual(config.api.reasoning_effort,'high')
        self.assertEqual(config.api.thinking,'enabled')
        self.assertEqual(config.code_repair.thinking,'disabled')
        self.assertEqual(config.code_repair.reasoning_effort,'max')

    def test_visual_request_respects_each_selected_effort(self):
        fixture=repair_test.RepairTests(methodName='runTest')
        for level in ('low','high','max'):
            with self.subTest(level=level):
                config=base_config(api={'thinking':'enabled','reasoning_effort':level})
                client=repair_test.StubClient(config,[fixture.response(fixture.valid_ui())])
                client.analyze(b'jpeg',{})
                sent=client.sent[0]
                self.assertEqual(sent['thinking'],{'type':'enabled'})
                self.assertEqual(sent['reasoning_effort'],level)
                self.assertGreaterEqual(sent['max_tokens'],4096)

    def test_visual_retry_never_silently_disables_requested_thinking(self):
        fixture=repair_test.RepairTests(methodName='runTest')
        config=base_config(api={'thinking':'enabled','reasoning_effort':'high'})
        client=repair_test.StubClient(config,[fixture.response(''),fixture.response(fixture.valid_ui())])
        client.analyze(b'jpeg',{})
        self.assertEqual(len(client.sent),2)
        self.assertTrue(all(sent['thinking']['type']=='enabled' for sent in client.sent))

    def test_visual_off_preserves_the_small_original_output_budget(self):
        fixture=repair_test.RepairTests(methodName='runTest')
        config=base_config(api={'thinking':'disabled','reasoning_effort':'max','max_tokens':900})
        client=repair_test.StubClient(config,[fixture.response(fixture.valid_ui())])
        client.analyze(b'jpeg',{})
        self.assertEqual(client.sent[0]['thinking']['type'],'disabled')
        self.assertEqual(client.sent[0]['max_tokens'],900)

    def test_budget_admission_accounts_for_thinking_tokens(self):
        with tempfile.TemporaryDirectory() as folder:
            config=base_config(api={'thinking':'enabled','reasoning_effort':'max'},budget={'per_day_cny':.1})
            guard=BudgetGuard(config,path=Path(folder)/'budget.json');guard.start_incident()
            allowed,reason=guard.reserve()
            self.assertFalse(allowed)
            self.assertIn('per_day_cny',reason)

    def test_lineup_request_sends_selected_thinking_and_effort(self):
        for mode,level in (('enabled','low'),('enabled','high'),('enabled','max'),('disabled','max')):
            response=MagicMock();response.__enter__.return_value=response
            response.read.return_value=json.dumps({'choices':[{'message':{'content':'{}'}}]}).encode()
            config={'api_key':'fixture-key','base_url':'https://api.deepseek.com','model':'deepseek-flash',
                    'temperature':0,'retries':0,'timeout':1,'thinking':mode,'reasoning_effort':level}
            with patch('urllib.request.urlopen',return_value=response) as request:
                self.assertEqual(deepseek.chat_json([],config),{})
            sent=json.loads(request.call_args.args[0].data)
            self.assertEqual(sent['thinking'],{'type':mode})
            self.assertEqual(sent['reasoning_effort'],level)

    def test_lineup_loader_restores_custom_effort_from_saved_json(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'deepseek.json'
            path.write_text(json.dumps({'api_key':'fixture-key','model':'deepseek-v4-pro',
                                        'thinking':'enabled','reasoning_effort':'max'}))
            config=deepseek.load_config(str(path))
        self.assertEqual((config['model'],config['thinking'],config['reasoning_effort']),('deepseek-v4-pro','enabled','max'))

    def test_save_restores_independent_model_and_effort_choices_without_changing_key(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);key=root/'key';key.write_text('fixture-private-key\n')
            target=root/'ai.yaml';ds=root/'deepseek.json'
            raw={'enabled':True,'mode':'auto','api':{'model':'deepseek-flash','key_file':str(key),'key_env':'OAS_FIXTURE_UNUSED'},
                 'code_repair':{'enabled':True},'budget':{'per_day_cny':2.5},'safety':{'max_actions':3}}
            target.write_text(yaml.safe_dump(raw))
            ds.write_text(json.dumps({'api_key':'fixture-private-key','search_api_key':'fixture-search-key'}))
            def read_config(**kwargs):return load_config(path=target,force=True)
            body=ai_router.AiConfigUpdate(model='deepseek-flash',thinking_enabled=True,reasoning_effort='low',
                code_repair_model='deepseek-v4-pro',code_repair_thinking_enabled=True,code_repair_reasoning_effort='max',
                lineup_model='deepseek-flash',lineup_thinking_enabled=False,lineup_reasoning_effort='high')
            with patch.object(ai_router,'load_config',side_effect=read_config),patch.object(ai_router,'DEFAULT_CONFIG_PATH',target), \
                 patch.object(ai_router,'DEEPSEEK_JSON_PATH',ds):
                result=ai_router.update_ai_config(body,Response())
            saved=yaml.safe_load(target.read_text());lineup=json.loads(ds.read_text())
            self.assertEqual(saved['budget'],raw['budget']);self.assertEqual(saved['safety'],raw['safety'])
            self.assertEqual(key.read_text(),'fixture-private-key\n')
            self.assertEqual(lineup['search_api_key'],'fixture-search-key')
            self.assertEqual(saved['api']['reasoning_effort'],'low')
            self.assertEqual(saved['code_repair']['reasoning_effort'],'max')
            self.assertEqual((lineup['thinking'],lineup['reasoning_effort']),('disabled','high'))
            self.assertEqual(result['code_repair_reasoning_effort'],'max')
            self.assertFalse(result['lineup_thinking_enabled'])

    def test_invalid_effort_is_rejected_before_any_write(self):
        with patch.object(ai_router,'_write_atomic_text') as write,self.assertRaises(HTTPException):
            ai_router.update_ai_config(ai_router.AiConfigUpdate(reasoning_effort='ultra-secret'),Response())
        write.assert_not_called()

    def test_text_only_pro_is_rejected_for_visual_repair_before_any_write(self):
        config=AiRecoveryConfig()
        with patch.object(ai_router,'load_config',return_value=config),patch.object(ai_router,'_read_yaml_dict',return_value={}), \
             patch.object(ai_router,'_write_atomic_text') as write,self.assertRaises(HTTPException):
            ai_router.update_ai_config(ai_router.AiConfigUpdate(model='deepseek-v4-pro'),Response())
        write.assert_not_called()

    def test_model_catalog_returns_capabilities_and_never_credentials(self):
        config=AiRecoveryConfig();config.api_key='fixture-secret-catalog'
        response=MagicMock();response.__enter__.return_value=response
        response.read.return_value=json.dumps({'data':[{'id':'deepseek-flash','name':'Flash',
                    'input_modalities':['text','image'],'api_key':'do-not-return',
                    'effort':{'supported_levels':['low','high','max'],'default_level':'high'}}]}).encode()
        ai_router._MODEL_CATALOG_CACHE.clear()
        with patch.object(ai_router,'load_config',return_value=config),patch('urllib.request.urlopen',return_value=response):
            result=ai_router.get_ai_models(Response())
        self.assertEqual(result['models'][0]['input_modalities'],['text','image'])
        self.assertNotIn('do-not-return',json.dumps(result));self.assertNotIn(config.api_key,json.dumps(result))

    def test_code_repair_roundtrips_reasoning_across_tool_calls_without_logging_it(self):
        fixture=repair_test.RepairTests(methodName='runTest');fixture.setUp()
        try:
            fixture.cfg.code_repair.thinking='enabled';fixture.cfg.code_repair.reasoning_effort='high'
            job=fixture.store.enqueue('oas1',fixture.payload);job=fixture.store.claim_next('oas1',2)
            call={'id':'read','type':'function','function':{'name':'read_source',
                  'arguments':json.dumps({'path':'tasks/Dummy/script_task.py'})}}
            first=fixture.response(None,[call],'tool_calls')
            first['choices'][0]['message']['reasoning_content']='private-reasoning-fixture'
            client=repair_test.StubClient(fixture.cfg,[first,fixture.response(None,fixture.repair_tool_calls(),'tool_calls')])
            manifest=RepairAgent(fixture.cfg,fixture.store,fixture.repo,client=client).run(job)
            self.assertTrue(manifest['test']['passed'])
            self.assertEqual(client.sent[0]['thinking'],{'type':'enabled'})
            self.assertEqual(client.sent[0]['reasoning_effort'],'high')
            assistant=next(row for row in client.sent[1]['messages'] if row['role']=='assistant')
            self.assertEqual(assistant['reasoning_content'],'private-reasoning-fixture')
            artifact=Path(fixture.store.get(job['id'])['artifact'])/'tools.json'
            self.assertNotIn('private-reasoning-fixture',artifact.read_text())
        finally:fixture.tearDown()


if __name__=='__main__':unittest.main()
