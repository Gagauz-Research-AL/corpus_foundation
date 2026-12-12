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

import labelstudio_export


class SplitSentencesTests(unittest.TestCase):
    def test_splits_on_sentence_boundaries(self):
        text = (
            'Prima propoziție. A doua propoziție! '
            'A treia propoziție?'
        )

        self.assertEqual(
            labelstudio_export.split_sentences(text),
            [
                'Prima propoziție.',
                'A doua propoziție!',
                'A treia propoziție?',
            ],
        )

    def test_drops_empty_sentences_and_strips_whitespace(self):
        self.assertEqual(
            labelstudio_export.split_sentences('  Prima propoziție.   '),
            ['Prima propoziție.'],
        )


class SplitSentencesProtectedTests(unittest.TestCase):
    def test_url_with_question_mark_is_not_split(self):
        url = 'https://example.com/a.aspx?Id=ABC'
        text = f'Visit {url} now. Next sentence.'
        tags = [{'word': url, 'type': 'url'}]

        self.assertEqual(
            labelstudio_export.split_sentences_protected(text, tags),
            [f'Visit {url} now.', 'Next sentence.'],
        )

    def test_email_is_not_split_at_dot(self):
        email = 'User@Example.COM'
        text = f'Write to {email} today. Next sentence.'
        tags = [{'word': email, 'type': 'email'}]

        self.assertEqual(
            labelstudio_export.split_sentences_protected(text, tags),
            [f'Write to {email} today.', 'Next sentence.'],
        )


class BuildTokenMapsTests(unittest.TestCase):
    def test_offsets_exclude_punctuation_and_keep_hyphens(self):
        text = 'Ana, are (mere) bir-bir.'

        exact_map, lower_map = labelstudio_export.build_token_maps(text)

        self.assertEqual(exact_map['Ana'], [(0, 3)])
        self.assertEqual(exact_map['are'], [(5, 8)])
        self.assertEqual(exact_map['mere'], [(10, 14)])
        self.assertEqual(exact_map['bir-bir'], [(16, 23)])
        self.assertEqual(lower_map['ana'], [(0, 3)])
        self.assertEqual(lower_map['bir-bir'], [(16, 23)])

        for word, occurrences in exact_map.items():
            for left_pos, right_pos in occurrences:
                self.assertEqual(text[left_pos:right_pos], word)


class FindTagOccurrencesTests(unittest.TestCase):
    def test_exact_match_wins_over_case_insensitive_fallback(self):
        exact_map, lower_map = labelstudio_export.build_token_maps(
            'Foo foo'
        )

        self.assertEqual(
            labelstudio_export.find_tag_occurrences(
                'Foo', exact_map, lower_map,
            ),
            [(0, 3)],
        )

    def test_case_insensitive_fallback_returns_all_occurrences(self):
        exact_map, lower_map = labelstudio_export.build_token_maps(
            'Foo foo'
        )

        self.assertEqual(
            labelstudio_export.find_tag_occurrences(
                'FOO', exact_map, lower_map,
            ),
            [(0, 3), (4, 7)],
        )

    def test_unknown_word_returns_empty_list(self):
        exact_map, lower_map = labelstudio_export.build_token_maps('Foo')

        self.assertEqual(
            labelstudio_export.find_tag_occurrences(
                'Bar', exact_map, lower_map,
            ),
            [],
        )


class BuildCandidatesTests(unittest.TestCase):
    def test_only_multi_variant_tags_have_candidates(self):
        self.assertEqual(
            labelstudio_export.build_candidates({
                'type': 'hyphenated-multi-variant',
                'candidate': 'continua',
            }),
            ['continua'],
        )
        self.assertEqual(
            labelstudio_export.build_candidates({
                'type': 'hyphenised',
                'candidate': 'ignored',
            }),
            [],
        )
        self.assertEqual(
            labelstudio_export.build_candidates({
                'type': 'hyphenated-multi-variant',
            }),
            [],
        )


class BuildTasksTests(unittest.TestCase):
    def make_corpus(self):
        return {
            'files': [{
                'file_name': 'book.pdf',
                'relative_path': 'nested',
                'pages': [{
                    'page_nr': 0,
                    'text': (
                        'bir-bir și Ana-Sözü și. '
                        'PREMYER-MINISTRU continuă aici.'
                    ),
                    'tags': [
                        {'word': 'bir-bir',
                         'type': 'hyphenised-reduplication'},
                        {'word': 'și', 'type': 'hyphenised'},
                        {'word': 'Ana-Sözü', 'type': 'proper-term'},
                        {'word': 'PREMYER-MINISTRU',
                         'type': 'proper-name'},
                        {'word': 'PREMYER-MINISTRU',
                         'type': 'dehyphenised-auto'},
                        {'word': 'continuă',
                         'type': 'hyphenated-multi-variant',
                         'candidate': 'continua'},
                        {'word': 'aici', 'type': 'romanism'},
                        {'word': 'missing', 'type': 'romanism'},
                    ],
                }],
            }],
        }

    def test_tasks_have_expected_shape_tags_and_offsets(self):
        stats = labelstudio_export.new_stats()

        tasks = labelstudio_export.build_tasks(
            self.make_corpus(), stats,
        )

        self.assertEqual(len(tasks), 2)
        self.assertEqual(stats['files'], 1)
        self.assertEqual(stats['pages'], 1)
        self.assertEqual(stats['sentences'], 2)
        self.assertEqual(stats['tasks'], 2)
        self.assertEqual(stats['tag_not_found'], 1)
        self.assertEqual(
            stats['tag_not_found_samples'][0]['word'], 'missing',
        )

        expected_data_keys = {
            'raw_text', 'file_name', 'relative_path', 'page_nr',
            'sentence_index', 'total_sentences', 'file_line', 'page_line',
            'tags',
        }

        seen_types = set()
        for task in tasks:
            self.assertEqual(set(task.keys()), {'data'})
            data = task['data']
            self.assertEqual(set(data.keys()), expected_data_keys)
            self.assertEqual(data['file_name'], 'book.pdf')
            self.assertEqual(data['relative_path'], 'nested')
            self.assertEqual(data['page_nr'], 0)
            self.assertEqual(data['total_sentences'], 2)
            self.assertEqual(data['file_line'], 'book.pdf | page 1')
            self.assertNotIn('predictions', task)
            self.assertNotIn('status', data)

            for tag in data['tags']:
                seen_types.add(tag['type'])
                self.assertEqual(
                    set(tag.keys()),
                    {'left_pos', 'right_pos', 'type', 'candidates'},
                )
                self.assertGreaterEqual(tag['left_pos'], 0)
                self.assertLess(tag['left_pos'], tag['right_pos'])
                self.assertLessEqual(tag['right_pos'], len(data['raw_text']))
                self.assertTrue(
                    data['raw_text'][tag['left_pos']:tag['right_pos']]
                )

        self.assertEqual(
            seen_types,
            {
                'hyphenised', 'romanism', 'hyphenated-multi-variant',
                'hyphenised-reduplication', 'proper-term', 'proper-name',
                'dehyphenised-auto',
            },
        )

        first, second = tasks
        self.assertEqual(first['data']['sentence_index'], 1)
        self.assertEqual(first['data']['page_line'], 'sentence 1/2 (50%)')
        self.assertEqual(second['data']['sentence_index'], 2)
        self.assertEqual(second['data']['page_line'], 'sentence 2/2 (100%)')

        first_tags = first['data']['tags']
        self.assertEqual(len(first_tags), 4)

        reduplication = [
            tag for tag in first_tags
            if tag['type'] == 'hyphenised-reduplication'
        ]
        self.assertEqual(len(reduplication), 1)
        self.assertEqual(
            first['data']['raw_text'][
                reduplication[0]['left_pos']:reduplication[0]['right_pos']
            ],
            'bir-bir',
        )

        hyphenised = [
            tag for tag in first_tags if tag['type'] == 'hyphenised'
        ]
        self.assertEqual(len(hyphenised), 2)
        for tag in hyphenised:
            self.assertEqual(
                first['data']['raw_text'][
                    tag['left_pos']:tag['right_pos']
                ],
                'și',
            )

        second_tags = second['data']['tags']
        self.assertEqual(len(second_tags), 4)
        overlapping = [
            tag for tag in second_tags
            if tag['type'] in ('proper-name', 'dehyphenised-auto')
        ]
        self.assertEqual(len(overlapping), 2)
        self.assertEqual(
            {(tag['left_pos'], tag['right_pos']) for tag in overlapping},
            {(0, 16)},
        )
        self.assertEqual(
            {tag['type'] for tag in overlapping},
            {'proper-name', 'dehyphenised-auto'},
        )

        multi_variant = [
            tag for tag in second_tags
            if tag['type'] == 'hyphenated-multi-variant'
        ]
        self.assertEqual(len(multi_variant), 1)
        self.assertEqual(multi_variant[0]['candidates'], ['continua'])
        self.assertEqual(
            second['data']['raw_text'][
                multi_variant[0]['left_pos']:multi_variant[0]['right_pos']
            ],
            'continuă',
        )

        for task in tasks:
            for tag in task['data']['tags']:
                if tag['type'] != 'hyphenated-multi-variant':
                    self.assertEqual(tag['candidates'], [])

    def test_deromanised_auto_tag_is_emitted_and_counted(self):
        corpus = {
            'files': [{
                'file_name': 'book.pdf',
                'pages': [{
                    'page_nr': 0,
                    'text': 'şedinţa',
                    'tags': [
                        {'word': 'şedinţa', 'type': 'deromanised-auto'},
                    ],
                }],
            }],
        }
        stats = labelstudio_export.new_stats()

        tasks = labelstudio_export.build_tasks(corpus, stats)

        self.assertEqual(len(tasks), 1)
        self.assertEqual(
            tasks[0]['data']['tags'],
            [{
                'left_pos': 0,
                'right_pos': len('şedinţa'),
                'type': 'deromanised-auto',
                'candidates': [],
            }],
        )
        self.assertEqual(stats['tag_types']['deromanised-auto'], 1)

    def test_url_email_phone_use_exact_substring_matching(self):
        corpus = {
            'files': [{
                'file_name': 'web.pdf',
                'pages': [{
                    'page_nr': 0,
                    'text': (
                        'Scrie https://a.com/x?y=1 user@b.com '
                        'și 022 28-18-04.'
                    ),
                    'tags': [
                        {'word': 'https://a.com/x?y=1', 'type': 'url'},
                        {'word': 'user@b.com', 'type': 'email'},
                        {'word': '022 28-18-04', 'type': 'phone'},
                    ],
                }],
            }],
        }
        stats = labelstudio_export.new_stats()

        tasks = labelstudio_export.build_tasks(corpus, stats)

        self.assertEqual(len(tasks), 1)
        tags = tasks[0]['data']['tags']
        self.assertEqual(
            {tag['type'] for tag in tags},
            {'url', 'email', 'phone'},
        )
        for tag in tags:
            raw_text = tasks[0]['data']['raw_text']
            self.assertLess(tag['left_pos'], tag['right_pos'])
            self.assertLessEqual(tag['right_pos'], len(raw_text))
            word = raw_text[tag['left_pos']:tag['right_pos']]
            expected = {
                'url': 'https://a.com/x?y=1',
                'email': 'user@b.com',
                'phone': '022 28-18-04',
            }[tag['type']]
            self.assertEqual(word, expected)

        self.assertEqual(stats['tag_types']['url'], 1)
        self.assertEqual(stats['tag_types']['email'], 1)
        self.assertEqual(stats['tag_types']['phone'], 1)
        self.assertEqual(stats['tag_not_found'], 0)
        self.assertIn('phone', stats['tag_types'])

    def test_substring_tags_emit_all_occurrences(self):
        corpus = {
            'files': [{
                'file_name': 'web.pdf',
                'pages': [{
                    'page_nr': 0,
                    'text': (
                        'Sună 022 28-18-04 acum. '
                        'Din nou 022 28-18-04 aici.'
                    ),
                    'tags': [
                        {'word': '022 28-18-04', 'type': 'phone'},
                    ],
                }],
            }],
        }

        tasks = labelstudio_export.build_tasks(
            corpus, labelstudio_export.new_stats(),
        )

        phone_tags = [
            tag for task in tasks for tag in task['data']['tags']
            if tag['type'] == 'phone'
        ]
        self.assertEqual(len(phone_tags), 2)
        for task in tasks:
            raw_text = task['data']['raw_text']
            for tag in task['data']['tags']:
                self.assertEqual(
                    raw_text[tag['left_pos']:tag['right_pos']],
                    '022 28-18-04',
                )

    def test_no_duplicate_identical_tag_entries_per_task(self):
        corpus = {
            'files': [{
                'file_name': 'dupes.pdf',
                'pages': [{
                    'page_nr': 0,
                    'text': 'Ana scrie.',
                    'tags': [
                        {'word': 'Ana', 'type': 'proper-term'},
                        {'word': 'ANA', 'type': 'proper-term'},
                    ],
                }],
            }],
        }

        tasks = labelstudio_export.build_tasks(
            corpus, labelstudio_export.new_stats(),
        )

        self.assertEqual(len(tasks), 1)
        keys = [
            (
                tag['left_pos'],
                tag['right_pos'],
                tag['type'],
                tuple(tag['candidates']),
            )
            for tag in tasks[0]['data']['tags']
        ]
        self.assertEqual(len(keys), len(set(keys)))

    def test_export_writes_plain_json_list(self):
        corpus = self.make_corpus()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_path = root / 'input.json'
            output_path = root / 'tasks.json'
            input_path.write_text(
                json.dumps(corpus, ensure_ascii=False), encoding='utf-8',
            )

            labelstudio_export.export(
                input_path=str(input_path),
                output_path=str(output_path),
                quiet=True,
            )

            written = json.loads(output_path.read_text(encoding='utf-8'))

        self.assertIsInstance(written, list)
        self.assertEqual(len(written), 2)
        self.assertTrue(all(set(task.keys()) == {'data'} for task in written))


if __name__ == '__main__':
    unittest.main()
