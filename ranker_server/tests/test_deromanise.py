import json
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
ETL_ROOT = REPO_ROOT.parent / 'initial_etl_raw_corpus'
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(ETL_ROOT) not in sys.path:
    sys.path.insert(0, str(ETL_ROOT))

import deromanise


class MapRomanismsTests(unittest.TestCase):
    def test_maps_romanian_diacritics_to_gagauz_equivalents(self):
        self.assertEqual(
            deromanise.map_romanisms('șțȘȚ'),
            'şţŞŢ',
        )

    def test_leaves_other_characters_unchanged(self):
        self.assertEqual(
            deromanise.map_romanisms('Ana are mere.'),
            'Ana are mere.',
        )


class FalseRomanianismBankTests(unittest.TestCase):
    def test_load_missing_bank_is_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / 'missing.txt'

            self.assertEqual(
                deromanise.load_false_romanianisms(str(missing)), set(),
            )

    def test_load_normalizes_lines_and_skips_empty_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'known_false_romanianisms.txt'
            path.write_text(
                'sțenariada\n\nşţenariadă\n',
                encoding='utf-8',
            )

            self.assertEqual(
                deromanise.load_false_romanianisms(str(path)),
                {'sţenariada', 'şţenariadă'},
            )

    def test_bank_hit_overrides_unknown_vocabulary_and_retargets_tags(self):
        page = {
            'page_nr': 0,
            'text': 'sțenariada aici.',
            'tags': [
                {'word': 'sțenariada', 'type': 'romanism'},
                {'word': 'sțenariada', 'type': 'proper-term'},
            ],
        }
        stats = deromanise.new_stats()

        deromanise.process_page(
            page, 'x.pdf', set(), stats, {'sţenariada'},
        )

        self.assertEqual(page['text'], 'sţenariada aici.')
        self.assertCountEqual(
            page['tags'],
            [
                {'word': 'sţenariada', 'type': 'proper-term'},
                {'word': 'sţenariada', 'type': 'deromanised-auto'},
            ],
        )
        self.assertEqual(stats['checked'], 1)
        self.assertEqual(stats['found'], 0)
        self.assertEqual(stats['not_found'], 0)
        self.assertEqual(stats['false_romanism_found'], 1)

    def test_mixed_diacritic_candidate_matches_normalized_bank_key(self):
        page = {
            'page_nr': 0,
            'text': 'şțenariadă, șțenariadă',
        }
        stats = deromanise.new_stats()

        deromanise.process_page(
            page, 'x.pdf', set(), stats, {'şţenariadă'},
        )

        self.assertEqual(
            page['text'], 'şţenariadă, şţenariadă',
        )
        self.assertEqual(
            page['tags'],
            [{'word': 'şţenariadă', 'type': 'deromanised-auto'}],
        )
        self.assertEqual(stats['false_romanism_found'], 2)
        self.assertEqual(stats['found'], 0)
        self.assertEqual(stats['not_found'], 0)

    def test_stale_tag_cleanup_preserves_deromanised_auto(self):
        page = {
            'page_nr': 0,
            'text': 'şedinţa',
            'tags': [
                {'word': 'şedinţa', 'type': 'deromanised-auto'},
            ],
        }

        deromanise.process_page(
            page, 'x.pdf', set(), deromanise.new_stats(), set(),
        )

        self.assertEqual(
            page['tags'],
            [{'word': 'şedinţa', 'type': 'deromanised-auto'}],
        )


class BuildKnownWordsTests(unittest.TestCase):
    def test_strips_punctuation_and_lowercases(self):
        corpus = {
            'files': [{
                'pages': [{'text': 'Ședința, 20-20 și FOO.'}],
            }],
        }

        known = deromanise.build_known_words(corpus)

        self.assertEqual(known, {'ședința', '20-20', 'și', 'foo'})


class ReplaceWordTests(unittest.TestCase):
    def test_replaces_whole_token_and_preserves_punctuation(self):
        text = '(ședința), ședința!'

        replaced = deromanise.replace_word(text, 'ședința', 'şedinţa')

        self.assertEqual(replaced, '(şedinţa), şedinţa!')

    def test_does_not_replace_inside_longer_word(self):
        self.assertEqual(
            deromanise.replace_word('foobar foo', 'foo', 'bar'),
            'foobar bar',
        )

    def test_handles_word_with_internal_quote(self):
        self.assertEqual(
            deromanise.replace_word("x a'b y", "a'b", "a'c"),
            "x a'c y",
        )
        self.assertEqual(
            deromanise.replace_word("(a'b)", "a'b", "a'c"),
            "(a'c)",
        )


class GatherCandidatesTests(unittest.TestCase):
    def test_skips_words_with_url_email_or_phone_tags(self):
        page = {
            'text': (
                'http://example.com/ședința userș@example.com '
                '022 28-18-04'
            ),
            'tags': [
                {'word': 'http://example.com/ședința', 'type': 'url'},
                {'word': 'userș@example.com', 'type': 'email'},
                {'word': '022 28-18-04', 'type': 'phone'},
            ],
        }

        self.assertEqual(deromanise.gather_candidates(page), [])

    def test_info_tagged_words_get_no_romanism_tag(self):
        tags = [
            {'word': 'http://example.com/ședința', 'type': 'url'},
            {'word': 'userș@example.com', 'type': 'email'},
            {'word': '022 28-18-04', 'type': 'phone'},
        ]
        page = {
            'page_nr': 0,
            'text': (
                'http://example.com/ședința userș@example.com '
                '022 28-18-04'
            ),
            'tags': [dict(tag) for tag in tags],
        }
        stats = deromanise.new_stats()

        deromanise.process_page(page, 'x.pdf', set(), stats)

        self.assertEqual(page['tags'], tags)
        self.assertEqual(stats['checked'], 0)
        self.assertEqual(stats['not_found'], 0)
        self.assertFalse(
            any(tag['type'] == 'romanism' for tag in page['tags'])
        )


class ProcessPageTests(unittest.TestCase):
    def test_option_b_success_replaces_word_and_keeps_no_tag(self):
        page = {'page_nr': 0, 'text': 'Ședința aici.'}
        stats = deromanise.new_stats()

        deromanise.process_page(
            page, 'x.pdf', {'şedinţa', 'aici'}, stats,
        )

        self.assertEqual(page['text'], 'Şedinţa aici.')
        self.assertNotIn('tags', page)
        self.assertEqual(stats['checked'], 1)
        self.assertEqual(stats['found'], 1)
        self.assertEqual(stats['not_found'], 0)

    def test_option_b_failure_adds_romanism_tag_without_candidate(self):
        page = {'page_nr': 1, 'text': 'Ședința'}
        stats = deromanise.new_stats()

        deromanise.process_page(page, 'x.pdf', set(), stats)

        self.assertEqual(page['text'], 'Ședința')
        self.assertEqual(page['tags'], [{'word': 'Ședința', 'type': 'romanism'}])
        self.assertNotIn('candidate', page['tags'][0])
        self.assertEqual(stats['checked'], 1)
        self.assertEqual(stats['found'], 0)
        self.assertEqual(stats['not_found'], 1)

        deromanise.process_page(page, 'x.pdf', set(), stats)

        self.assertEqual(page['tags'], [{'word': 'Ședința', 'type': 'romanism'}])

    def test_retargets_tags_and_leaves_dehyphenised_auto_unchanged(self):
        page = {
            'page_nr': 2,
            'text': 'Ședința',
            'tags': [
                {'word': 'Ședința', 'type': 'romanism'},
                {'word': 'Ședința', 'type': 'proper-term'},
            ],
            'dehyphenised_auto': [
                {'word': 'Ședința', 'case_type': 'title_case', 'pass': 1},
            ],
        }
        stats = deromanise.new_stats()

        deromanise.process_page(page, 'x.pdf', {'şedinţa'}, stats)

        self.assertEqual(page['text'], 'Şedinţa')
        self.assertEqual(
            page['tags'],
            [{'word': 'Şedinţa', 'type': 'proper-term'}],
        )
        self.assertEqual(
            page['dehyphenised_auto'],
            [{'word': 'Ședința', 'case_type': 'title_case', 'pass': 1}],
        )
        self.assertEqual(stats['found'], 1)
        self.assertEqual(stats['not_found'], 0)


class DeromaniseIntegrationTests(unittest.TestCase):
    def test_false_romanism_bank_rerun_is_idempotent(self):
        corpus = {
            'metadata': {'unique_words_count': 0, 'stats': {}},
            'files': [{
                'file_name': 'x.pdf',
                'pages': [{'page_nr': 0, 'text': 'sțenariada'}],
            }],
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_path = root / 'input.json'
            output_path = root / 'output.json'
            output2_path = root / 'output_rerun.json'
            bank_path = root / 'known_false_romanianisms.txt'
            input_path.write_text(
                json.dumps(corpus, ensure_ascii=False), encoding='utf-8',
            )
            bank_path.write_text('sţenariada\n', encoding='utf-8')

            deromanise.deromanise(
                input_path=str(input_path),
                output_path=str(output_path),
                bank_path=str(bank_path),
                quiet=True,
            )
            deromanise.deromanise(
                input_path=str(output_path),
                output_path=str(output2_path),
                bank_path=str(bank_path),
                quiet=True,
            )

            output = json.loads(output_path.read_text(encoding='utf-8'))
            rerun = json.loads(output2_path.read_text(encoding='utf-8'))

        self.assertEqual(output['files'][0]['pages'][0]['text'], 'sţenariada')
        self.assertEqual(
            output['files'][0]['pages'][0]['tags'],
            [{'word': 'sţenariada', 'type': 'deromanised-auto'}],
        )
        stats = output['metadata']['stats']['deromanise']
        self.assertEqual(stats['false_romanism_found'], 1)
        self.assertEqual(rerun['files'], output['files'])
        self.assertEqual(
            rerun['metadata']['stats']['deromanise'], stats,
        )

    def test_output_stats_and_rerun_idempotence(self):
        corpus = {
            'metadata': {'unique_words_count': 0, 'stats': {}},
            'files': [{
                'file_name': 'x.pdf',
                'pages': [
                    {'page_nr': 0, 'text': 'ședința'},
                    {'page_nr': 1, 'text': 'şedinţa'},
                ],
            }],
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_path = root / 'input.json'
            output_path = root / 'output.json'
            output2_path = root / 'output_rerun.json'
            input_path.write_text(
                json.dumps(corpus, ensure_ascii=False), encoding='utf-8',
            )

            deromanise.deromanise(
                input_path=str(input_path),
                output_path=str(output_path),
                quiet=True,
            )
            deromanise.deromanise(
                input_path=str(output_path),
                output_path=str(output2_path),
                quiet=True,
            )

            output = json.loads(output_path.read_text(encoding='utf-8'))
            rerun = json.loads(output2_path.read_text(encoding='utf-8'))

        self.assertEqual(output['files'][0]['pages'][0]['text'], 'şedinţa')
        self.assertNotIn('tags', output['files'][0]['pages'][0])

        stats = output['metadata']['stats']['deromanise']
        self.assertEqual(
            set(stats.keys()),
            {
                'checked', 'found', 'not_found', 'romanism_tags',
                'false_romanism_found',
                'case_stats', 'found_examples', 'not_found_examples',
            },
        )
        self.assertEqual(stats['checked'], 1)
        self.assertEqual(stats['found'], 1)
        self.assertEqual(stats['not_found'], 0)
        self.assertEqual(stats['romanism_tags'], 0)

        self.assertEqual(
            rerun['files'][0]['pages'][0]['text'],
            output['files'][0]['pages'][0]['text'],
        )
        self.assertEqual(
            rerun['metadata']['stats']['deromanise'], stats,
        )


if __name__ == '__main__':
    unittest.main()
