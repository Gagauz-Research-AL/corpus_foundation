import json
import sys
import tempfile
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


def make_vocab(exact=(), lower=None):
    exact_set = set(exact)
    if lower is None:
        lower_set = {word.lower() for word in exact_set}
    else:
        lower_set = set(lower)
    return exact_set, lower_set


def new_stats():
    return {
        'case': {'exact': 0, 'lower': 0, 'upper': 0, 'title': 0, 'mixed': 0},
        'preserved': {
            'known_hyphenated': 0,
            'proper_term': 0,
            'proper_name': 0,
            'reduplication': 0,
        },
        'multi_variant': {'count': 0, 'samples': []},
        'multi_hyphen': {
            'candidates': 0,
            'hyphens_seen': 0,
            'capped': 0,
            'kept': 0,
            'removed': 0,
        },
        'failures': {'unique': 0, 'total': 0, 'samples': []},
        'stale_tags_dropped': 0,
    }


def new_pass_stats():
    return {'detected': 0, 'resolved': 0, 'unresolved': 0, 'phases': {}}


class IsReduplicationTests(unittest.TestCase):
    def setUp(self):
        self.vocab = make_vocab({'bir', 'biri', 'Hêy'})

    def test_known_repeated_parts_are_reduplication(self):
        for word in ('bir-bir', 'biri-biri', 'Hêy-hêy', 'bir-bir-bir'):
            with self.subTest(word=word):
                self.assertTrue(
                    dehyphenise.is_reduplication(word, self.vocab)
                )

    def test_non_reduplications_and_unknown_parts_are_false(self):
        for word in ('bir-iki', '20-20', '-', 'bir-', 'xyz-xyz'):
            with self.subTest(word=word):
                self.assertFalse(
                    dehyphenise.is_reduplication(word, self.vocab)
                )


class GenerateVariantsTests(unittest.TestCase):
    def test_single_hyphen_identity_is_excluded(self):
        self.assertEqual(dehyphenise.generate_variants('a-b'), ['ab'])

    def test_all_non_identity_keep_or_remove_combinations(self):
        self.assertEqual(
            dehyphenise.generate_variants('a-b-c'),
            ['abc', 'a-bc', 'ab-c'],
        )

    def test_too_many_hyphens_returns_no_variants(self):
        word = 'a-a-a-a-a-a-a-a'
        self.assertEqual(word.count('-'), 7)
        self.assertEqual(dehyphenise.generate_variants(word), [])


class GreedyPartialTests(unittest.TestCase):
    def test_joins_longest_known_chunks(self):
        vocab = make_vocab({'premyer', 'ministru'})
        self.assertEqual(
            dehyphenise.greedy_partial(
                ['premyer', 'minis', 'tru'], vocab
            ),
            ['premyer', 'ministru'],
        )

    def test_keeps_unknown_parts_separate(self):
        vocab = make_vocab()
        self.assertEqual(
            dehyphenise.greedy_partial(['foo', 'bar'], vocab),
            ['foo', 'bar'],
        )

    def test_prefers_the_longest_matching_chunk(self):
        vocab = make_vocab({'abc', 'abcd'})
        self.assertEqual(
            dehyphenise.greedy_partial(['ab', 'c', 'd'], vocab),
            ['abcd'],
        )


class ResolveWordTests(unittest.TestCase):
    def resolve(self, word, vocab=None, known_hyph=None, patterns=None):
        return dehyphenise.resolve_word(
            word,
            1,
            vocab if vocab is not None else make_vocab(),
            known_hyph if known_hyph is not None else set(),
            known_hyph if known_hyph is not None else set(),
            patterns if patterns is not None else [],
        )

    def test_phase_p_people_or_org_name(self):
        result = self.resolve('PREMYER-MINISTRU')

        self.assertEqual(result['phase'], 'P')
        self.assertEqual(result['action'], 'proper_name')
        self.assertEqual(result['tag_type'], 'proper-name')
        self.assertTrue(result['resolved'])
        self.assertFalse(result['auto'])
        self.assertIsNone(result['new_word'])

    def test_phase_p_proper_term(self):
        result = self.resolve('Ana-Sözü')

        self.assertEqual(result['phase'], 'P')
        self.assertEqual(result['action'], 'proper_term')
        self.assertEqual(result['tag_type'], 'proper-term')
        self.assertTrue(result['resolved'])
        self.assertFalse(result['auto'])

    def test_phase_r_hyphenised_reduplication(self):
        result = self.resolve('bir-bir', vocab=make_vocab({'bir'}))

        self.assertEqual(result['phase'], 'R')
        self.assertEqual(result['action'], 'reduplication')
        self.assertEqual(result['tag_type'], 'hyphenised-reduplication')
        self.assertTrue(result['resolved'])
        self.assertFalse(result['auto'])
        self.assertIsNone(result['new_word'])

    def test_phase_b_known_hyphenated_term(self):
        result = self.resolve(
            'premyer-ministru', known_hyph={'premyer-ministru'},
        )

        self.assertEqual(result['phase'], 'B')
        self.assertEqual(result['action'], 'known_hyphenated')
        self.assertTrue(result['resolved'])
        self.assertFalse(result['auto'])
        self.assertIsNone(result['tag_type'])

    def test_phase_b_multi_variant_when_joined_word_is_known(self):
        result = self.resolve(
            'premyer-ministru',
            vocab=make_vocab({'premyerministru'}),
            known_hyph={'premyer-ministru'},
        )

        self.assertEqual(result['phase'], 'B')
        self.assertEqual(result['action'], 'multi_variant')
        self.assertEqual(result['tag_type'], 'hyphenated-multi-variant')
        self.assertEqual(result['candidate'], 'premyerministru')
        self.assertTrue(result['resolved'])

    def test_phase_a_whole_word_join(self):
        result = self.resolve(
            'bir-iki', vocab=make_vocab({'biriki'}),
        )

        self.assertEqual(result['phase'], 'A')
        self.assertEqual(result['action'], 'whole_word')
        self.assertEqual(result['new_word'], 'biriki')
        self.assertEqual(result['tag_type'], 'dehyphenised-auto')
        self.assertTrue(result['auto'])
        self.assertEqual(result['case'], 'exact')
        self.assertEqual(result['hyphens_after'], 0)

    def test_phase_c_known_term_variant(self):
        result = self.resolve(
            'premyer-minis-tru',
            known_hyph={'premyer-ministru'},
        )

        self.assertEqual(result['phase'], 'C')
        self.assertEqual(result['action'], 'term_variant')
        self.assertEqual(result['new_word'], 'premyer-ministru')
        self.assertEqual(result['tag_type'], 'dehyphenised-auto')
        self.assertTrue(result['auto'])
        self.assertEqual(result['hyphens_after'], 1)

    def test_phase_c_partial_join_keeps_unresolved_hyphens(self):
        result = self.resolve(
            'premyer-minis-tru',
            vocab=make_vocab({'premyer', 'ministru'}),
        )

        self.assertEqual(result['phase'], 'C')
        self.assertEqual(result['action'], 'partial')
        self.assertEqual(result['new_word'], 'premyer-ministru')
        self.assertEqual(result['tag_type'], 'hyphenised')
        self.assertFalse(result['resolved'])
        self.assertFalse(result['auto'])
        self.assertEqual(result['hyphens_after'], 1)

    def test_phase_c_caps_too_many_hyphens(self):
        result = self.resolve('a-b-c-d-e-f-g-h')

        self.assertEqual(result['phase'], 'C')
        self.assertTrue(result['capped'])
        self.assertEqual(result['action'], 'unresolved')
        self.assertEqual(result['tag_type'], 'hyphenised')
        self.assertFalse(result['resolved'])
        self.assertEqual(result['hyphens_before'], 7)


class InfoTagTests(unittest.TestCase):
    def test_url_email_and_phone_are_info_tag_types(self):
        self.assertTrue(
            {'url', 'email', 'phone'} <= dehyphenise._INFO_TAG_TYPES
        )


class ProcessPageTests(unittest.TestCase):
    def process(self, page, vocab, known_hyph=None, pass_no=1):
        stats = new_stats()
        pass_stats = new_pass_stats()
        failed_map = {}
        dehyphenise.process_page(
            page,
            'test.pdf',
            pass_no,
            pass_stats,
            stats,
            vocab,
            known_hyph if known_hyph is not None else set(),
            known_hyph if known_hyph is not None else set(),
            [],
            failed_map,
        )
        return stats, pass_stats, failed_map

    def test_proper_name_and_proper_term_get_tags_but_no_auto_entries(self):
        page = {
            'page_nr': 0,
            'text': 'PREMYER-MINISTRU și Ana-Sözü.',
        }

        stats, pass_stats, _ = self.process(page, make_vocab())

        self.assertEqual(page['text'], 'PREMYER-MINISTRU și Ana-Sözü.')
        self.assertEqual(
            page['tags'],
            [
                {'word': 'PREMYER-MINISTRU', 'type': 'proper-name'},
                {'word': 'Ana-Sözü', 'type': 'proper-term'},
            ],
        )
        self.assertNotIn('dehyphenised_auto', page)
        self.assertEqual(stats['preserved']['proper_name'], 1)
        self.assertEqual(stats['preserved']['proper_term'], 1)
        self.assertEqual(pass_stats['resolved'], 2)

    def test_reduplication_is_tagged_and_never_dehyphenised(self):
        page = {'page_nr': 1, 'text': 'bir-bir și biri-biri.'}
        vocab = make_vocab({'bir', 'biri'})

        stats, pass_stats, _ = self.process(page, vocab)

        self.assertEqual(page['text'], 'bir-bir și biri-biri.')
        self.assertEqual(
            page['tags'],
            [
                {'word': 'bir-bir', 'type': 'hyphenised-reduplication'},
                {'word': 'biri-biri', 'type': 'hyphenised-reduplication'},
            ],
        )
        self.assertNotIn('dehyphenised_auto', page)
        self.assertEqual(stats['preserved']['reduplication'], 2)
        self.assertEqual(pass_stats['resolved'], 2)

    def test_auto_entry_shape_retargeting_and_rerun_safety(self):
        page = {
            'page_nr': 3,
            'text': 'Şedin-ţa, aici.',
            'tags': [{'word': 'Şedin-ţa', 'type': 'romanism'}],
        }
        vocab = make_vocab({'Şedinţa', 'aici'})

        stats, pass_stats, _ = self.process(page, vocab)

        self.assertEqual(page['text'], 'Şedinţa, aici.')
        self.assertEqual(
            page['tags'],
            [
                {'word': 'Şedinţa', 'type': 'romanism'},
                {'word': 'Şedinţa', 'type': 'dehyphenised-auto'},
            ],
        )
        self.assertEqual(
            page['dehyphenised_auto'],
            [{'word': 'Şedinţa', 'case_type': 'exact_case', 'pass': 1}],
        )
        self.assertEqual(
            set(page['dehyphenised_auto'][0].keys()),
            {'word', 'case_type', 'pass'},
        )
        self.assertEqual(pass_stats['resolved'], 1)

        first_tags = list(page['tags'])
        first_auto = list(page['dehyphenised_auto'])
        self.process(page, vocab, pass_no=2)

        self.assertEqual(page['tags'], first_tags)
        self.assertEqual(page['dehyphenised_auto'], first_auto)

    def test_duplicate_page_tags_are_deduped(self):
        page = {
            'page_nr': 0,
            'text': 'PREMYER-MINISTRU',
            'tags': [
                {'word': 'PREMYER-MINISTRU', 'type': 'proper-name'},
                {'word': 'PREMYER-MINISTRU', 'type': 'proper-name'},
            ],
        }

        self.process(page, make_vocab())

        self.assertEqual(
            page['tags'],
            [{'word': 'PREMYER-MINISTRU', 'type': 'proper-name'}],
        )

    def test_url_email_phone_tags_are_preserved_and_not_reprocessed(self):
        tags = [
            {'word': 'http://example.com/a-b', 'type': 'url'},
            {'word': 'user@example.com', 'type': 'email'},
            {'word': '022 28-18-04', 'type': 'phone'},
        ]
        page = {
            'page_nr': 0,
            'text': (
                'http://example.com/a-b user@example.com 022 28-18-04'
            ),
            'tags': [dict(tag) for tag in tags],
        }

        stats, pass_stats, failed_map = self.process(page, make_vocab())

        self.assertEqual(
            page['text'],
            'http://example.com/a-b user@example.com 022 28-18-04',
        )
        self.assertEqual(page['tags'], tags)
        self.assertEqual(pass_stats['detected'], 0)
        self.assertEqual(failed_map, {})
        self.assertNotIn('dehyphenised_auto', page)

    def test_partial_join_keeps_hyphenised_tag_and_records_failure(self):
        page = {'page_nr': 2, 'text': 'premyer-minis-tru.'}
        vocab = make_vocab({'premyer', 'ministru'})

        stats, pass_stats, failed_map = self.process(page, vocab)

        self.assertEqual(page['text'], 'premyer-ministru.')
        self.assertEqual(
            page['tags'],
            [{'word': 'premyer-ministru', 'type': 'hyphenised'}],
        )
        self.assertNotIn('dehyphenised_auto', page)
        self.assertEqual(pass_stats['resolved'], 0)
        self.assertEqual(pass_stats['unresolved'], 1)
        self.assertEqual(
            failed_map, {('test.pdf', 2, 'premyer-ministru'): 1}
        )


class DehypheniseIntegrationTests(unittest.TestCase):
    def test_two_pass_output_failed_file_and_rerun_safety(self):
        corpus = {
            'metadata': {'unique_words_count': 0, 'stats': {}},
            'files': [{
                'file_name': 'x.pdf',
                'pages': [{
                    'page_nr': 0,
                    'text': 'premyer-minis-tru și şedin-ţa',
                }],
            }],
        }
        bank = make_vocab({'premyer', 'ministru', 'şedinţa', 'și'})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_path = root / 'raw.json'
            output_path = root / 'dehyphenised.json'
            output2_path = root / 'dehyphenised_rerun.json'
            failed_path = root / 'failed.json'
            failed2_path = root / 'failed_rerun.json'
            input_path.write_text(
                json.dumps(corpus, ensure_ascii=False), encoding='utf-8',
            )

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
                            input_path=str(input_path),
                            output_path=str(output_path),
                            failed_path=str(failed_path),
                            quiet=True,
                        )
                        dehyphenise.dehyphenise(
                            input_path=str(output_path),
                            output_path=str(output2_path),
                            failed_path=str(failed2_path),
                            quiet=True,
                        )

            output = json.loads(output_path.read_text(encoding='utf-8'))
            rerun = json.loads(output2_path.read_text(encoding='utf-8'))
            failed = json.loads(failed_path.read_text(encoding='utf-8'))

        page = output['files'][0]['pages'][0]
        self.assertEqual(page['text'], 'premyer-ministru și şedinţa')
        self.assertEqual(
            page['tags'],
            [
                {'word': 'premyer-ministru', 'type': 'hyphenised'},
                {'word': 'şedinţa', 'type': 'dehyphenised-auto'},
            ],
        )
        self.assertEqual(
            page['dehyphenised_auto'],
            [{'word': 'şedinţa', 'case_type': 'exact_case', 'pass': 1}],
        )

        stats = output['metadata']['stats']['dehyphenise']
        self.assertEqual(
            set(stats.keys()),
            {
                'pass1', 'pass2', 'totals', 'case', 'preserved',
                'multi_variant', 'multi_hyphen', 'failures',
                'stale_tags_dropped',
            },
        )
        self.assertIsNotNone(stats['pass1'])
        self.assertIsNotNone(stats['pass2'])
        self.assertEqual(output['metadata']['unique_words_count'], 3)
        self.assertEqual(
            output['metadata']['hyphenated_candidates_count'],
            stats['totals']['detected'],
        )

        self.assertEqual(set(failed.keys()), {'terms'})
        self.assertEqual(len(failed['terms']), 1)
        term = failed['terms'][0]
        self.assertEqual(
            set(term.keys()), {'candidate', 'file_name', 'page', 'pass'},
        )
        self.assertEqual(term['candidate'], 'premyer-ministru')
        self.assertEqual(term['file_name'], 'x.pdf')
        self.assertEqual(term['page'], 0)
        self.assertIn(term['pass'], (1, 2))

        rerun_page = rerun['files'][0]['pages'][0]
        self.assertEqual(rerun_page['text'], page['text'])
        self.assertEqual(rerun_page['tags'], page['tags'])
        self.assertEqual(
            rerun_page['dehyphenised_auto'], page['dehyphenised_auto'],
        )
        tag_keys = [
            (tag['word'], tag['type']) for tag in rerun_page['tags']
        ]
        self.assertEqual(len(tag_keys), len(set(tag_keys)))
        auto_words = [
            entry['word'] for entry in rerun_page['dehyphenised_auto']
        ]
        self.assertEqual(len(auto_words), len(set(auto_words)))


if __name__ == '__main__':
    unittest.main()
