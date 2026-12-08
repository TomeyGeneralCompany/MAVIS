import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mavis import ai_client as ai


class LocalWriterTests(unittest.TestCase):
    def test_structured_writer_and_unload(self):
        messages = [{'role': 'user', 'content': 'Return JSON including closing_script'}]
        reply = {'message': {'content': '<think>hidden</think>{"script":"hello"}'}}
        with patch.object(ai, '_post_json', return_value=reply) as post:
            self.assertEqual(ai._ollama_local(messages, 9000), '{"script":"hello"}')
        payload = post.call_args_list[0].args[1]
        self.assertEqual(payload['model'], 'qwen3:4b')
        self.assertFalse(payload['think'])
        self.assertEqual(payload['options']['num_predict'], 4096)
        self.assertEqual(payload['options']['num_ctx'], 8192)
        self.assertIn('closing_script', payload['format']['required'])
        self.assertIn('facts', payload['format']['required'])
        self.assertIn('language', payload['format']['required'])
        short_draft = ' '.join(['garden'] * 84)
        script_schema = payload['format']['properties']['script']
        self.assertLess(len(short_draft), script_schema['minLength'])
        self.assertLess(script_schema['minLength'], script_schema['maxLength'])
        self.assertIn('/no_think', payload['messages'][-1]['content'])
        self.assertNotIn('/no_think', messages[-1]['content'])
        self.assertEqual(post.call_args_list[1].args[1], {'model': 'qwen3:4b', 'keep_alive': 0})

    def test_bad_output_is_rejected_and_model_unloaded(self):
        cases = [({'done_reason': 'length', 'message': {'content': 'partial'}}, 'truncated'),
                 ({'message': {'content': '<think>unfinished'}}, 'incomplete thinking'),
                 ({'message': {'content': ' '}}, 'no final answer')]
        for data, error in cases:
            with self.subTest(error=error):
                with patch.object(ai, '_post_json', return_value=data) as post:
                    with self.assertRaisesRegex(RuntimeError, error):
                        ai._ollama_local([], 100)
                self.assertEqual(post.call_count, 2)

    def test_script_schema_and_http_failure_unload(self):
        with patch.object(ai, '_post_json', side_effect=[RuntimeError('offline'), {}]) as post:
            with self.assertRaisesRegex(RuntimeError, 'offline'):
                ai._ollama_local([{'role': 'user', 'content': 'JSON with "script"'}], 512)
        self.assertEqual(post.call_args_list[0].args[1]['format']['required'], ['script'])
        self.assertEqual(post.call_count, 2)

    def test_citations_cannot_be_generated_without_article_sources(self):
        for sources in ([], ['s1', 's2']):
            with patch.object(ai, '_post_json', return_value={'message': {'content': '{}'}}) as post:
                ai.chat_ollama('Return JSON with closing_script', source_ids=sources)
            facts = post.call_args_list[0].args[1]['format']['properties']['facts']
            if not sources:
                self.assertEqual(facts['maxItems'], 0)
            else:
                self.assertEqual(facts['items']['properties']['source_id']['enum'], sources)
                self.assertNotIn('maxItems', facts)

    def test_review_verdict_has_a_bounded_schema(self):
        schema = {'type': 'string', 'enum': ['ALLOW', 'BLOCK']}
        with patch.object(ai, '_post_json', return_value={'message': {'content': '"ALLOW"'}}) as post:
            self.assertEqual(ai.chat_ollama('Review', structured=False, max_tokens=32,
                                            response_schema=schema), '"ALLOW"')
        self.assertEqual(post.call_args_list[0].args[1]['format'], schema)
        self.assertEqual(post.call_args_list[0].args[1]['options']['num_predict'], 32)

    def test_public_writer_ignores_old_cloud_provider_setting(self):
        with patch.dict(os.environ, {'AI_SERVICE': 'openrouter'}), \
             patch.object(ai, '_post_json', return_value={'message': {'content': 'local answer'}}) as post:
            self.assertEqual(ai.chat_ollama('test', system='system test'), 'local answer')
        self.assertEqual([call.args[0] for call in post.call_args_list], [
            'http://localhost:11434/api/chat', 'http://127.0.0.1:11434/api/generate',
        ])
        self.assertEqual(post.call_args_list[0].args[1]['messages'][0],
                         {'role': 'system', 'content': 'system test'})


if __name__ == '__main__':
    unittest.main()
