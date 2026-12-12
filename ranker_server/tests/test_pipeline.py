import json
import os
import string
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

import dehyphenise
import deromanise
import extract_text
import labelstudio_export
import mark_files


class FakePage:
    def __init__(self, text):
        self._text = text

    def get_text(self):
        return self._text


class FakeDocument:
    def __init__(self, pages):
        self._pages = [FakePage(text) for text in pages]

    def __iter__(self):
        return iter(self._pages)

    def __len__(self):
        return len(self._pages)

    def __getitem__(self, index):
        return self._pages[index]

    def close(self):
        pass


def make_fake_client(pages_by_name):
    def document(path):
        name = os.path.basename(str(path))
        return FakeDocument(pages_by_name[name])

    return types.SimpleNamespace(Document=document)


class PipelineSmokeTest(unittest.TestCase):
    def test_small_corpus_round_trip(self):
        pages = {
            'book.pdf': [
                'Ana-Sözü și bir-bir. Ședința aici.',
            ],
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / 'pdfs'
            pdf_dir.mkdir()
            (pdf_dir / 'book.pdf').write_bytes(b'dummy')

            registry_path = root / 'registry.json'
            raw_path = root / 'raw_corpus.json'
            dehyphenised_path = root / 'dehyphenised_corpus.json'
            failed_path = root / 'dehyphenised_failed.json'
            deromanised_path = root / 'deromanised_corpus.json'
            tasks_path = root / 'labelstudio_import.json'

            client = make_fake_client(pages)

            argv = [
                'mark_files.py',
                '-d', str(pdf_dir),
                '-r', str(registry_path),
                '-t', '0',
                '-s', str(root / 'missing_skip.json'),
            ]
            with mock.patch.object(mark_files, 'pyMupdfClient', client):
                with mock.patch.object(sys, 'argv', argv):
                    mark_files.main()

            allowed_chars = set(
                string.ascii_letters
                + string.digits
                + '-'
                + 'äçêıöşţüÄÊÇIİÖŞŢÜ'
                + 'șțȘȚ'
            )
            with mock.patch.object(
                extract_text, 'load_all_configs', lambda: None
            ):
                with mock.patch.object(
                    extract_text, 'pyMupdfClient', client
                ):
                    with mock.patch.object(
                        extract_text, '_allowed_chars', allowed_chars
                    ):
                        with mock.patch.object(
                            extract_text, '_allowed_patterns', []
                        ):
                            with mock.patch.object(
                                extract_text,
                                '_not_allowed_patterns', [],
                            ):
                                with mock.patch.object(
                                    extract_text,
                                    '_transformations', [],
                                ):
                                    with mock.patch.object(
                                        extract_text,
                                        '_illegal_chars', {},
                                    ):
                                        extract_text.extract(
                                            registry_path=str(registry_path),
                                            corpus_location=str(raw_path),
                                            quiet=True,
                                        )

            bank = ({'bir'}, {'bir'})
            with mock.patch.object(
                dehyphenise, 'load_known_words', return_value=bank,
            ):
                with mock.patch.object(
                    dehyphenise, 'load_known_hyphenated',
                    return_value=(set(), set()),
                ):
                    with mock.patch.object(
                        dehyphenise, 'load_patterns', return_value=[],
                    ):
                        dehyphenise.dehyphenise(
                            input_path=str(raw_path),
                            output_path=str(dehyphenised_path),
                            failed_path=str(failed_path),
                            quiet=True,
                        )

            deromanise.deromanise(
                input_path=str(dehyphenised_path),
                output_path=str(deromanised_path),
                quiet=True,
            )
            labelstudio_export.export(
                input_path=str(deromanised_path),
                output_path=str(tasks_path),
                quiet=True,
            )

            raw = json.loads(raw_path.read_text(encoding='utf-8'))
            dehyphenised = json.loads(
                dehyphenised_path.read_text(encoding='utf-8')
            )
            deromanised = json.loads(
                deromanised_path.read_text(encoding='utf-8')
            )
            tasks = json.loads(tasks_path.read_text(encoding='utf-8'))

        self.assertEqual(raw['metadata']['stats']['extract']['files'], 1)
        self.assertEqual(len(raw['files'][0]['pages']), 1)
        self.assertNotIn('tags', raw['files'][0]['pages'][0])

        dehyphenised_tags = {
            (tag['word'], tag['type'])
            for tag in dehyphenised['files'][0]['pages'][0]['tags']
        }
        self.assertEqual(
            dehyphenised_tags,
            {
                ('Ana-Sözü', 'proper-term'),
                ('bir-bir', 'hyphenised-reduplication'),
            },
        )

        deromanised_tags = {
            (tag['word'], tag['type'])
            for tag in deromanised['files'][0]['pages'][0]['tags']
        }
        self.assertEqual(
            deromanised_tags,
            {
                ('Ana-Sözü', 'proper-term'),
                ('bir-bir', 'hyphenised-reduplication'),
                ('Ședința', 'romanism'),
                ('și', 'romanism'),
            },
        )

        emitted_types = {
            tag['type']
            for task in tasks
            for tag in task['data']['tags']
        }
        self.assertEqual(
            emitted_types,
            {
                'proper-term',
                'hyphenised-reduplication',
                'romanism',
            },
        )
        for task in tasks:
            self.assertEqual(set(task.keys()), {'data'})
            for tag in task['data']['tags']:
                self.assertLess(tag['left_pos'], tag['right_pos'])
                self.assertLessEqual(
                    tag['right_pos'], len(task['data']['raw_text'])
                )
                self.assertTrue(
                    task['data']['raw_text'][
                        tag['left_pos']:tag['right_pos']
                    ]
                )


if __name__ == '__main__':
    unittest.main()
