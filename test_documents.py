import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path

import batch
import checker
from document_input import InputError, read_document, read_path

ROOT = Path(__file__).resolve().parent


class DocumentTests(unittest.TestCase):
    def test_invalid_pdf_and_bad_text(self):
        with self.assertRaisesRegex(InputError, 'recognizable PDF'):
            read_document('test.pdf', b'plain text')
        with self.assertRaisesRegex(InputError, 'UTF-8'):
            read_document('test.txt', b'\xff')

    @unittest.skipUnless(importlib.util.find_spec('pypdf'), 'optional PDF dependency not installed')
    def test_pdf_import_and_seeded_flags(self):
        corpus = checker.load_corpus(ROOT / 'corpus.jsonl')
        text = read_path(ROOT / 'examples' / 'fiche-fr-demo.pdf')
        results, meta = checker.run_check(text, corpus)
        self.assertEqual(meta['detected'], 'fr')
        self.assertEqual(len(results), 6)
        self.assertTrue(results[0]['sentence'].endswith('compressions thoraciques.'))
        self.assertEqual(sum(r['verdict'] == checker.CONFLICT for r in results), 2)

    @unittest.skipUnless(importlib.util.find_spec('pypdf'), 'optional PDF dependency not installed')
    def test_blank_pdf_does_not_pass_as_checked(self):
        from io import BytesIO
        from pypdf import PdfWriter
        writer = PdfWriter()
        writer.add_blank_page(612, 792)
        out = BytesIO()
        writer.write(out)
        with self.assertRaisesRegex(InputError, 'no extractable text'):
            read_document('empty.pdf', out.getvalue())

    def test_batch_preserves_input_and_continues_after_bad_file(self):
        corpus = checker.load_corpus(ROOT / 'corpus.jsonl')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            valid = path / '=name.txt'
            original = (ROOT / 'examples' / 'sample_fiche_fr.txt').read_bytes()
            valid.write_bytes(original)
            (path / 'bad<&>.pdf').write_bytes(b'not a PDF')
            rows = batch.review_folder(path, corpus)
            self.assertEqual([row[2] for row in rows], ['Flagged', 'Not checked'])
            self.assertEqual(rows[0][5], 2)
            self.assertIsNone(rows[1][3])
            self.assertIn('bad&lt;&amp;&gt;.pdf', batch.render_html(rows))
            target = path / 'export.csv'
            batch.write_csv(rows, target)
            with target.open(encoding='utf-8-sig', newline='') as stream:
                self.assertEqual(list(csv.reader(stream))[1][0], "'=name.txt")
            self.assertEqual(valid.read_bytes(), original)
