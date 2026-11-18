import io
import json
import os
import re
import string
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import extract_text_v2


_GLOBAL_NAMES = (
    '_allowed_chars',
    '_allowed_patterns',
    '_not_allowed_patterns',
    '_transformations',
    '_illegal_chars',
)


def new_stats():
    return {
        'soft_hyphen_joins': 0,
        'blacklist_removals': {},
        'transformations_applied': {},
        'tokens_kept': 0,
        'tokens_dropped': 0,
    }


class FakePage:
    def __init__(self, text):
        self._text = text

    def get_text(self):
        return self._text


class FakeDocument:
    def __init__(self, pages):
        self._pages = [FakePage(text) for text in pages]
        self.closed = False

    def __len__(self):
        return len(self._pages)

    def __getitem__(self, index):
        return self._pages[index]

    def close(self):
        self.closed = True


def make_fake_client(pages_by_name):
    created = []

    def document(path):
        name = os.path.basename(str(path))
        doc = FakeDocument(pages_by_name[name])
        created.append(doc)
        return doc

    return types.SimpleNamespace(Document=document), created


class ExtractTextTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = {
            name: getattr(extract_text_v2, name) for name in _GLOBAL_NAMES
        }
        extract_text_v2._allowed_chars = set(
            string.ascii_letters + string.digits + " .,!?;:'\"()[]-"
        )
        extract_text_v2._allowed_patterns = []
        extract_text_v2._not_allowed_patterns = []
        extract_text_v2._transformations = []
        extract_text_v2._illegal_chars = {}

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(extract_text_v2, name, value)


class StripSurroundingPunctuationTests(unittest.TestCase):
    def test_strips_leading_and_trailing_punctuation(self):
        self.assertEqual(
            extract_text_v2.strip_surrounding_punctuation('„word,'),
            ('word', '„', ','),
        )
        self.assertEqual(
            extract_text_v2.strip_surrounding_punctuation('...word!?'),
            ('word', '...', '!?'),
        )

    def test_keeps_hyphens_at_the_edges(self):
        self.assertEqual(
            extract_text_v2.strip_surrounding_punctuation('-word-'),
            ('-word-', '', ''),
        )

    def test_plain_word_has_no_punctuation(self):
        self.assertEqual(
            extract_text_v2.strip_surrounding_punctuation('word'),
            ('word', '', ''),
        )


class PassesFilterTests(ExtractTextTestCase):
    def test_allowed_characters_pass(self):
        extract_text_v2._allowed_chars = set('abc')
        self.assertTrue(extract_text_v2.passes_filter('abc'))

    def test_allowed_pattern_is_fallback(self):
        extract_text_v2._allowed_chars = set('abc')
        extract_text_v2._allowed_patterns = [re.compile(r'\d+-\w+')]
        self.assertTrue(extract_text_v2.passes_filter('123-abc'))
        self.assertFalse(extract_text_v2.passes_filter('123_abc'))

    def test_unknown_word_fails_both_stages(self):
        extract_text_v2._allowed_chars = set('abc')
        extract_text_v2._allowed_patterns = [re.compile(r'\d+')]
        self.assertFalse(extract_text_v2.passes_filter('abX'))


class ProcessTextTests(ExtractTextTestCase):
    def test_soft_hyphen_join(self):
        stats = new_stats()
        result = extract_text_v2.process_text('co\u00ad operate', stats)

        self.assertEqual(result, 'cooperate')
        self.assertEqual(stats['soft_hyphen_joins'], 1)

    def test_blacklist_replaces_with_space_and_collapses_horizontal_space(self):
        extract_text_v2._not_allowed_patterns = [re.compile('REMOVE ME')]
        stats = new_stats()

        result = extract_text_v2.process_text(
            'alpha REMOVE ME\t beta REMOVE ME gamma', stats,
        )

        self.assertEqual(result, 'alpha beta gamma')
        self.assertEqual(stats['blacklist_removals']['REMOVE ME'], 2)

    def test_plain_substring_transformations_are_applied_in_order(self):
        extract_text_v2._transformations = [('foo', 'bar'), ('bar', 'baz')]
        stats = new_stats()

        result = extract_text_v2.process_text('foo baz foo', stats)

        self.assertEqual(result, 'baz baz baz')
        self.assertEqual(stats['transformations_applied']['foo -> bar'], 2)
        self.assertEqual(stats['transformations_applied']['bar -> baz'], 2)

    def test_illegal_characters_are_grouped_by_char(self):
        extract_text_v2._allowed_chars = set('abc')
        extract_text_v2._allowed_patterns = []
        stats = new_stats()

        result = extract_text_v2.process_text('abXcd abYcd abXcd', stats)

        self.assertEqual(result, '')
        self.assertEqual(stats['tokens_dropped'], 3)
        self.assertEqual(extract_text_v2._illegal_chars['X'], {'abXcd'})
        self.assertEqual(extract_text_v2._illegal_chars['Y'], {'abYcd'})

    def test_illegal_report_format_is_grouped(self):
        extract_text_v2._allowed_chars = set('abc')
        extract_text_v2._illegal_chars = {'X': {'abXcd'}}
        buffer = io.StringIO()

        with redirect_stdout(buffer):
            extract_text_v2.get_illegal_chars_report()

        self.assertEqual(
            buffer.getvalue(),
            "----------\nillegal group:'X':\n  'abXcd'\n",
        )


class ExtractTests(ExtractTextTestCase):
    def test_extract_output_shape_and_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / 'pdfs'
            pdf_dir.mkdir()
            (pdf_dir / 'sample.pdf').write_bytes(b'dummy')

            registry_path = root / 'registry.json'
            registry_path.write_text(json.dumps({
                'files': [{
                    'file_name': 'sample.pdf',
                    'directory': str(pdf_dir),
                    'unprocessed_pages': [1],
                }],
            }), encoding='utf-8')

            corpus_path = root / 'raw_corpus_v2.json'
            client, created = make_fake_client({
                'sample.pdf': [
                    'Hello world.',
                    'this page is skipped',
                    'co\u00ad operate today',
                ],
            })

            with mock.patch.object(
                extract_text_v2, 'load_all_configs', lambda: None
            ):
                with mock.patch.object(
                    extract_text_v2, 'pyMupdfClient', client
                ):
                    corpus = extract_text_v2.extract(
                        registry_path=str(registry_path),
                        corpus_location=str(corpus_path),
                        quiet=True,
                    )

            written = json.loads(corpus_path.read_text(encoding='utf-8'))

        self.assertTrue(created[0].closed)
        self.assertEqual(corpus, written)

        self.assertEqual(set(corpus.keys()), {'metadata', 'files'})
        self.assertEqual(len(corpus['files']), 1)

        file_entry = corpus['files'][0]
        self.assertEqual(set(file_entry.keys()), {'file_name', 'pages'})
        self.assertEqual(file_entry['file_name'], 'sample.pdf')
        self.assertEqual(
            [page['page_nr'] for page in file_entry['pages']], [0, 2]
        )
        self.assertEqual(file_entry['pages'][0]['text'], 'Hello world.')
        self.assertEqual(file_entry['pages'][1]['text'], 'cooperate today')

        for page in file_entry['pages']:
            self.assertEqual(set(page.keys()), {'page_nr', 'text'})
            self.assertNotIn('tags', page)
            self.assertNotIn('status', page)

        self.assertNotIn('tags', corpus)
        self.assertNotIn('status', corpus)

        metadata = corpus['metadata']
        self.assertEqual(metadata['unique_words_count'], 4)
        self.assertIn('stats', metadata)
        self.assertIn('extract', metadata['stats'])

        stats = metadata['stats']['extract']
        for key in (
            'files', 'pages', 'skipped_pages', 'tokens_kept',
            'tokens_dropped', 'unique_words', 'blacklist_removals',
            'transformations_applied', 'soft_hyphen_joins', 'illegal_chars',
        ):
            self.assertIn(key, stats)

        self.assertEqual(stats['files'], 1)
        self.assertEqual(stats['pages'], 2)
        self.assertEqual(stats['skipped_pages'], 1)
        self.assertEqual(stats['soft_hyphen_joins'], 1)
        self.assertEqual(stats['unique_words'], 4)

    def test_extract_missing_registry_pdf_fails_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry_path = root / 'registry.json'
            registry_path.write_text(json.dumps({
                'files': [{
                    'file_name': 'missing.pdf',
                    'directory': str(root),
                    'unprocessed_pages': [],
                }],
            }), encoding='utf-8')

            with mock.patch.object(
                extract_text_v2, 'load_all_configs', lambda: None
            ):
                with self.assertRaises(FileNotFoundError):
                    extract_text_v2.extract(
                        registry_path=str(registry_path),
                        corpus_location=str(root / 'out.json'),
                        quiet=True,
                    )

    def test_build_skip_map_requires_file_name(self):
        with self.assertRaises(KeyError):
            extract_text_v2.build_skip_map({'files': [{'directory': '.'}]})

    def test_build_skip_map_keeps_only_non_empty_page_sets(self):
        result = extract_text_v2.build_skip_map({
            'files': [
                {'file_name': 'a.pdf', 'unprocessed_pages': [1, 2]},
                {'file_name': 'b.pdf', 'unprocessed_pages': []},
            ],
        })

        self.assertEqual(result, {'a.pdf': {1, 2}})


if __name__ == '__main__':
    unittest.main()
