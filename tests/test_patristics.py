import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mavis.editorial_policy import review, screen_restrictions
from mavis.media_research import write_mascot_content
from mavis.patristic_sources import attach_sources, is_patristic, passages, validate_citations


class EditorialRestrictionTests(unittest.TestCase):
    def test_no_third_party_patristic_bundle_or_external_links(self):
        root = Path(__file__).resolve().parents[1]
        self.assertFalse((root / 'mavis/patristic_index.json').exists())
        src = (root / 'mavis/patristic_sources.py').read_text(encoding='utf-8')
        self.assertNotIn('newadvent.org', src)
        self.assertNotIn('youtube.com', src)
        self.assertEqual(passages('Clement of Rome'), [])

    def test_code_level_restrictions_block_prohibited_advocacy_without_llm(self):
        with self.assertRaisesRegex(ValueError, 'editorial policy'):
            screen_restrictions({'script': 'You should convert to Eastern Orthodoxy today.'})
        with self.assertRaisesRegex(ValueError, 'editorial policy'):
            screen_restrictions({'script': 'We must accept biological evolution as true.'})
        with self.assertRaisesRegex(ValueError, 'editorial policy'):
            screen_restrictions({'script': 'Join socialism to fix the economy.'})
        # Neutral or Reformed framing passes deterministic screen
        screen_restrictions({'script': 'A Reformed reading of early church doctrine grounded in Scripture.'})

    def test_reviewer_combines_code_screen_and_local_model(self):
        self.assertFalse(is_patristic('How to change a tire'))
        with patch('mavis.ai_client.chat_ollama', side_effect=['"ALLOW"', '"BLOCK"']) as model:
            review({'script': 'A Reformed reading of church history grounded in biblical teaching.'})
            with self.assertRaisesRegex(ValueError, 'editorial policy'):
                review({'script': 'A subtle endorsement that the model catches.'})
        self.assertEqual(model.call_args.kwargs['response_schema'], {'type': 'string', 'enum': ['ALLOW', 'BLOCK']})
        self.assertIn('not advocacy', model.call_args.kwargs['system'])
        # Deterministic block stops before calling the model at all
        with patch('mavis.ai_client.chat_ollama') as model:
            with self.assertRaisesRegex(ValueError, 'editorial policy'):
                review({'script': 'Convert to Eastern Orthodoxy.'})
            model.assert_not_called()

    def test_optional_user_supplied_passages_work_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            user_rows = [{
                'source_id': 'user-1',
                'author': 'User Note',
                'work': 'Local Study',
                'passage': '1',
                'text': 'Faith and grace are grounded in Scripture.',
            }]
            (root / 'patristic_sources.json').write_text(json.dumps(user_rows), encoding='utf-8')
            primary = passages('early church', root=root)
            self.assertEqual([p['source_id'] for p in primary], ['user-1'])
            content = {'script': 'As noted, "Faith and grace are grounded in Scripture."'}
            self.assertEqual(validate_citations(content, primary, infer=True), primary)
            attach_sources(content, primary)
            attach_sources(content, primary)
            self.assertEqual(content['description'].count('Primary passages:'), 1)

            closing = 'faith ' * 34 + 'alone'
            data = dict(
                title='Early church faith', description='A Reformed reading',
                script='doctrine ' * 170 + closing, closing_script=closing,
                mood='calm', thumbnail_phrase='Faith', tags=[], facts=[],
                patristic_citations=[dict(source_id='user-1', passage='1', quote='')],
            )
            with patch('mavis.ai_client.chat_ollama', return_value=json.dumps(data)):
                result = write_mascot_content('early church faith', {'sources': [], 'patristic': primary})
            self.assertEqual(validate_citations(result, primary), primary)


if __name__ == '__main__':
    unittest.main()
