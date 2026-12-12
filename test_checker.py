import unittest
from pathlib import Path

import checker

ROOT = Path(__file__).resolve().parent


class ClaimReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = checker.load_corpus(ROOT / 'corpus.jsonl')

    def test_document_languages_and_seeded_cases(self):
        for file, lang, expected in [('sample_fiche.txt', 'en', 3),
                                     ('sample_fiche_2.txt', 'en', 4),
                                     ('sample_fiche_fr.txt', 'fr', 2),
                                     ('sample_fiche_de.txt', 'de', 3)]:
            with self.subTest(language=lang, example=file):
                text = (ROOT / 'examples' / file).read_text(encoding='utf-8')
                results, meta = checker.run_check(text, self.corpus)
                self.assertEqual(meta['detected'], lang)
                flags = [r for r in results if r['verdict'] == checker.CONFLICT]
                self.assertEqual(len(flags), expected)
                for item in flags:
                    self.assertTrue(item['suggestion'])
                    self.assertEqual(item['matches'][0]['lang'], lang)
                    self.assertTrue(item['suggestion'].endswith(item['matches'][0]['text']))

    def test_uncertain_language_cannot_issue_correction(self):
        results, meta = checker.run_check('Drucktiefe 7 cm.', self.corpus)
        self.assertEqual(meta['detected'], 'und')
        self.assertEqual(results[0]['verdict'], checker.REVIEW)
        self.assertIsNone(results[0]['suggestion'])

    def test_override_shown_separately_from_detection(self):
        _, meta = checker.run_check('Drucktiefe 7 cm.', self.corpus, 'de')
        self.assertEqual(meta['lang'], 'de')
        self.assertIn('selected: German', checker.language_summary(meta))

    def test_unrelated_text_has_no_suggestion(self):
        results, meta = checker.run_check('Le poète dessine une comète en carton.', self.corpus)
        self.assertEqual(meta['detected'], 'fr')
        self.assertIn(results[0]['verdict'], (checker.NO_SOURCE, checker.REVIEW))
        self.assertIsNone(results[0]['suggestion'])
