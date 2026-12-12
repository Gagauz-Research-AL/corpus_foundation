import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parent.parent
ETL_ROOT = REPO_ROOT.parent / 'initial_etl_raw_corpus'
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(ETL_ROOT) not in sys.path:
    sys.path.insert(0, str(ETL_ROOT))

import mark_files


class FakePage:
    def __init__(self, text):
        self._text = text

    def get_text(self):
        return self._text


class FakeDocument:
    def __init__(self, pages):
        self._pages = [FakePage(text) for text in pages]
        self.closed = False

    def __iter__(self):
        return iter(self._pages)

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


class FindAllPdfsTests(unittest.TestCase):
    def test_recursive_discovery_and_non_pdf_filtering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'a.pdf').write_bytes(b'dummy')
            (root / 'B.PDF').write_bytes(b'dummy')
            (root / 'notes.txt').write_bytes(b'dummy')
            nested = root / 'nested'
            nested.mkdir()
            (nested / 'c.pdf').write_bytes(b'dummy')
            (nested / 'data.json').write_bytes(b'{}')

            found = {
                relative_path: Path(file_path).name
                for file_path, relative_path in mark_files.find_all_pdfs(str(root))
            }

        self.assertEqual(found, {
            'a.pdf': 'a.pdf',
            'B.PDF': 'B.PDF',
            'nested/c.pdf': 'c.pdf',
        })


class LoadSkipRegistryTests(unittest.TestCase):
    def test_missing_file_returns_empty_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / 'skip.json'
            self.assertEqual(mark_files.load_skip_registry(str(missing)), {})

    def test_none_path_returns_empty_registry(self):
        self.assertEqual(mark_files.load_skip_registry(None), {})

    def test_valid_file_returns_page_sets(self):
        with tempfile.TemporaryDirectory() as tmp:
            skip_path = Path(tmp) / 'skip.json'
            skip_path.write_text(
                json.dumps({'a.pdf': [1, 3], 'b.pdf': []}),
                encoding='utf-8',
            )

            loaded = mark_files.load_skip_registry(str(skip_path))

        self.assertEqual(loaded, {'a.pdf': {1, 3}, 'b.pdf': set()})
        self.assertIsInstance(loaded['a.pdf'], set)


class GetUnprocessedPagesTests(unittest.TestCase):
    def test_threshold_and_skip_pages(self):
        client, _ = make_fake_client({
            'sample.pdf': ['', 'x' * 300, 'x' * 301],
        })

        with mock.patch.object(mark_files, 'pyMupdfClient', client):
            pages = mark_files.get_unprocessed_pages(
                'sample.pdf', text_threshold=300, skip_pages={1},
            )

        self.assertEqual(pages, [0])

    def test_zero_and_threshold_lengths_are_marked(self):
        client, _ = make_fake_client({
            'sample.pdf': ['', 'x' * 10, 'x' * 11],
        })

        with mock.patch.object(mark_files, 'pyMupdfClient', client):
            pages = mark_files.get_unprocessed_pages(
                'sample.pdf', text_threshold=10,
            )

        self.assertEqual(pages, [0, 1])

    def test_document_is_closed(self):
        client, created = make_fake_client({'sample.pdf': ['text']})

        with mock.patch.object(mark_files, 'pyMupdfClient', client):
            mark_files.get_unprocessed_pages('sample.pdf')

        self.assertTrue(created[0].closed)

    def test_pdf_read_error_fails_fast(self):
        def broken_document(path):
            raise RuntimeError('cannot read PDF')

        client = types.SimpleNamespace(Document=broken_document)

        with mock.patch.object(mark_files, 'pyMupdfClient', client):
            with self.assertRaises(RuntimeError):
                mark_files.get_unprocessed_pages('broken.pdf')


class MainTests(unittest.TestCase):
    def test_main_writes_registry_with_expected_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / 'pdfs'
            pdf_dir.mkdir()
            (pdf_dir / 'a.pdf').write_bytes(b'dummy')
            nested = pdf_dir / 'nested'
            nested.mkdir()
            (pdf_dir / 'b.pdf').write_bytes(b'dummy')
            (nested / 'c.pdf').write_bytes(b'dummy')
            (pdf_dir / 'ignore.txt').write_text('x', encoding='utf-8')

            skip_path = root / 'skip.json'
            skip_path.write_text(json.dumps({'a.pdf': [0]}), encoding='utf-8')
            registry_path = root / 'registry.json'

            client, _ = make_fake_client({
                'a.pdf': ['low', 'this page is long enough'],
                'b.pdf': ['', 'also long enough'],
                'c.pdf': ['tiny'],
            })

            argv = [
                'mark_files.py',
                '-d', str(pdf_dir),
                '-r', str(registry_path),
                '-t', '5',
                '-s', str(skip_path),
            ]

            with mock.patch.object(mark_files, 'pyMupdfClient', client):
                with mock.patch.object(sys, 'argv', argv):
                    returned = mark_files.main()

            written = json.loads(registry_path.read_text(encoding='utf-8'))

        self.assertEqual(returned, written)
        self.assertEqual(set(written.keys()), {'files'})
        self.assertEqual(len(written['files']), 3)

        by_name = {entry['file_name']: entry for entry in written['files']}
        self.assertEqual(set(by_name), {'a.pdf', 'b.pdf', 'c.pdf'})

        for entry in written['files']:
            self.assertEqual(
                set(entry.keys()),
                {'file_name', 'relative_path', 'directory', 'unprocessed_pages'},
            )
            self.assertEqual(entry['directory'], str(pdf_dir))
            self.assertIsInstance(entry['unprocessed_pages'], list)

        self.assertEqual(by_name['a.pdf']['relative_path'], '')
        self.assertEqual(by_name['b.pdf']['relative_path'], '')
        self.assertEqual(by_name['c.pdf']['relative_path'], 'nested')
        self.assertEqual(by_name['a.pdf']['unprocessed_pages'], [])
        self.assertEqual(by_name['b.pdf']['unprocessed_pages'], [0])
        self.assertEqual(by_name['c.pdf']['unprocessed_pages'], [0])

    def test_skip_lookup_is_keyed_by_relative_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / 'pdfs'
            nested = pdf_dir / 'nested'
            nested.mkdir(parents=True)
            (nested / 'c.pdf').write_bytes(b'dummy')

            registry_path = root / 'registry.json'
            skip_path = root / 'skip.json'
            client, _ = make_fake_client({'c.pdf': ['tiny']})

            cases = [
                ('c.pdf', [0]),
                ('nested/c.pdf', []),
            ]
            for skip_key, expected in cases:
                with self.subTest(skip_key=skip_key):
                    skip_path.write_text(
                        json.dumps({skip_key: [0]}), encoding='utf-8',
                    )
                    argv = [
                        'mark_files.py',
                        '-d', str(pdf_dir),
                        '-r', str(registry_path),
                        '-t', '5',
                        '-s', str(skip_path),
                    ]

                    with mock.patch.object(
                        mark_files, 'pyMupdfClient', client
                    ):
                        with mock.patch.object(sys, 'argv', argv):
                            mark_files.main()

                    written = json.loads(
                        registry_path.read_text(encoding='utf-8')
                    )

                    self.assertEqual(
                        written['files'][0]['relative_path'], 'nested',
                    )
                    self.assertEqual(
                        written['files'][0]['unprocessed_pages'], expected,
                    )

    def test_main_with_no_pdfs_returns_empty_list_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_dir = root / 'empty'
            empty_dir.mkdir()
            registry_path = root / 'registry.json'

            argv = [
                'mark_files.py',
                '-d', str(empty_dir),
                '-r', str(registry_path),
            ]

            with mock.patch.object(sys, 'argv', argv):
                returned = mark_files.main()

            self.assertEqual(returned, [])
            self.assertFalse(registry_path.exists())


if __name__ == '__main__':
    unittest.main()
