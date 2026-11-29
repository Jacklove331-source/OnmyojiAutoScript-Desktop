"""Model defaults agree with the real Flash API ID; custom overrides survive."""
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi import Response
from module.ai_recovery.config import AiRecoveryConfig
from module.lineup import deepseek
from module.server import ai_router


class ModelDefaultsTests(unittest.TestCase):
    def test_missing_lineup_config_uses_current_flash_id(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{'DEEPSEEK_API_KEY':'fixture-key'}):
            config=deepseek.load_config(str(Path(folder)/'missing.json'))
        self.assertEqual(config['model'],'deepseek-flash')

    def test_explicit_custom_lineup_model_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'custom.json';path.write_text(json.dumps({'model':'custom-lineup','api_key':'fixture-key'}))
            self.assertEqual(deepseek.load_config(str(path))['model'],'custom-lineup')

    def test_api_shows_matching_flash_defaults(self):
        with patch.object(ai_router,'load_config',return_value=AiRecoveryConfig()),patch.object(ai_router,'_read_deepseek_json',return_value={}):
            values=ai_router._read_unified_ai_config()
        self.assertEqual([values[key] for key in ('model','code_repair_model','lineup_model')],['deepseek-flash']*3)

    def test_empty_code_model_displays_the_model_it_actually_inherits(self):
        config=AiRecoveryConfig();config.api.model='custom-vision'
        with patch.object(ai_router,'load_config',return_value=config),patch.object(ai_router,'_read_deepseek_json',return_value={}):
            self.assertEqual(ai_router._read_unified_ai_config()['code_repair_model'],'custom-vision')

    def test_separate_custom_models_are_preserved(self):
        config=AiRecoveryConfig();config.code_repair.model='custom-code'
        with patch.object(ai_router,'load_config',return_value=config),patch.object(ai_router,'_read_deepseek_json',return_value={'model':'custom-lineup'}):
            values=ai_router._read_unified_ai_config()
        self.assertEqual(values['code_repair_model'],'custom-code')
        self.assertEqual(values['lineup_model'],'custom-lineup')

    def request_body(self,url):
        response=MagicMock();response.__enter__.return_value=response
        response.read.return_value=json.dumps({'choices':[{'message':{'content':'{}'}}]}).encode()
        config={'api_key':'fixture-key','base_url':url,'model':'deepseek-flash','timeout':1,'retries':0,'temperature':0.2}
        with patch('urllib.request.urlopen',return_value=response) as request:
            self.assertEqual(deepseek.chat_json([],config),{})
        return json.loads(request.call_args.args[0].data)

    def test_official_flash_uses_high_thinking_by_default(self):
        body=self.request_body('https://api.deepseek.com')
        self.assertEqual(body['model'],'deepseek-flash')
        self.assertEqual(body['thinking'],{'type':'enabled'})
        self.assertEqual(body['reasoning_effort'],'high')

    def test_other_providers_do_not_receive_deepseek_specific_parameters(self):
        self.assertNotIn('thinking',self.request_body('https://example.invalid/v1'))

    def test_saving_without_a_lineup_override_does_not_reintroduce_chat(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);config=AiRecoveryConfig()
            with patch.object(ai_router,'load_config',return_value=config), \
                 patch.object(ai_router,'_read_yaml_dict',return_value={}), \
                 patch.object(ai_router,'_read_deepseek_json',return_value={}), \
                 patch.object(ai_router,'_read_unified_ai_config',return_value={}), \
                 patch.object(ai_router,'_resolve_key_file_path',return_value=root/'empty.key'), \
                 patch.object(ai_router,'DEFAULT_CONFIG_PATH',root/'ai.yaml'), \
                 patch.object(ai_router,'DEEPSEEK_JSON_PATH',root/'deepseek.json'):
                ai_router.update_ai_config(ai_router.AiConfigUpdate(),Response())
            self.assertEqual(json.loads((root/'deepseek.json').read_text())['model'],'deepseek-flash')


if __name__=='__main__':
    unittest.main()
