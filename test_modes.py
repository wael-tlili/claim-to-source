import tempfile
import unittest
from pathlib import Path

import checker
import cross_language
from document_input import InputError
from private_library import load_reference_folder

ROOT = Path(__file__).resolve().parent


class ModeTests(unittest.TestCase):
    def test_private_corpus_isolated_and_cited_locally(self):
        library = load_reference_folder(ROOT / 'demo-references')
        self.assertEqual(len(library), 1)
        text = (ROOT / 'examples' / 'private_library_demo.txt').read_text(encoding='utf-8')
        results, _ = checker.run_check(text, library)
        self.assertEqual(results[0]['verdict'], checker.CONFLICT)
        self.assertEqual(results[0]['matches'][0]['url'], '')
        self.assertIn('Local reference wording', results[0]['suggestion'])
        self.assertNotIn('href=', checker.render_cards(results))

    def test_missing_or_malformed_library_fails_instead_of_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaises(InputError):
                load_reference_folder(path)
            (path / 'bad.pdf').write_text('invalid', encoding='utf-8')
            with self.assertRaisesRegex(InputError, 'Could not index reference bad.pdf'):
                load_reference_folder(path)

    def test_cross_language_discrepancy_and_context_limit(self):
        corpus = checker.load_corpus(ROOT / 'corpus.jsonl')
        text = (ROOT / 'examples' / 'cross_language_demo.txt').read_text(encoding='utf-8')
        rows = cross_language.compare(text, corpus)
        self.assertEqual([status for _, status, _, _ in rows[0][2]], ['Possible numeric discrepancy'] * 3)
        self.assertEqual([status for _, status, _, _ in rows[1][2]], ['Within cited numerical bounds'] * 3)
        rows = cross_language.compare('For infant CPR, the chest compression depth is 5 cm.', corpus)
        self.assertEqual(rows[0][1], 'Outside supported scope')

    def test_unknown_numeric_form_abstains(self):
        corpus = checker.load_corpus(ROOT / 'corpus.jsonl')
        row = cross_language.compare('For adult CPR, the chest compression depth is four centimetres.', corpus)[0]
        self.assertTrue(all(x[1] == 'Not comparable' for x in row[2]))
