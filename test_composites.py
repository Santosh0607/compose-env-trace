"""Regression coverage for one bounded embedded reference; no Docker or real data."""
import json
import unittest

import compose_env_trace as app


def project(value):
    return 'services:\n  web:\n    image: busybox\n    environment:\n      RESULT: ' + value + '\n'


class CompositeReference(unittest.TestCase):
    def test_missing_blank_and_nonempty(self):
        query = project('"SYNTHETIC_LEFT${PRIVATE_INPUT}SYNTHETIC_RIGHT"')
        for supplied, state in [(None, None), ('', 'empty'), ('SYNTHETIC_SECRET', 'nonempty')]:
            with self.subTest(state=state):
                data = [] if supplied is None else ['# fixture\nPRIVATE_INPUT=' + supplied + '\n']
                report = app.trace('web', 'RESULT', query, [], data, None)
                self.assertEqual(report['winner'], dict(source='compose', line=5, state='nonempty', kind='composite'))
                self.assertEqual(report['result'], 'nonempty')
                self.assertEqual(report['interpolation'], {
                    'status': 'missing-input' if supplied is None else 'resolved',
                    'from': None if state is None else dict(source='input[1]', line=2, state=state),
                    'shadowed': [], 'literal_text_present': True})
                output = json.dumps(report) + app.human(report)
                for marker in ['SYNTHETIC_', 'PRIVATE_INPUT']:
                    self.assertNotIn(marker, output)

    def test_fixed_text_on_either_side_and_whole_reference(self):
        for expr, kind, state in [('"left${X}"', 'composite', 'nonempty'),
                                 ('"${X}right"', 'composite', 'nonempty'),
                                 ('" ${X}"', 'composite', 'nonempty'),
                                 ('"' + 'x'*128 + '${X}' + 'y'*128 + '"', 'composite', 'nonempty'),
                                 ('"${X}"', 'reference', 'empty')]:
            with self.subTest(expr=expr):
                report = app.trace('web', 'RESULT', project(expr), [], [], None)
                self.assertEqual(report['winner']['kind'], kind)
                self.assertEqual(report['result'], state)

    def test_reject_unsupported_shapes_without_values(self):
        for scalar in [
            'RAW_MARKER${X}', "'RAW_MARKER${X}'", '"RAW_MARKER${Y}${X}"',
            '"RAW_MARKER${X:-word}"', '"RAW_MARKER${X-word}"', '"RAW_MARKER${X:+word}"',
            '"RAW_MARKER${X:?required}"', '"RAW_MARKER${${X}}"', '"RAW_MARKER$$${X}"',
            '"RAW_MARKER\\${X}"', '"RAW_MARKER$X"', '"RAW_MARKER${X}#end"',
            '"RAW_MARKER${COMPOSE_PROJECT_NAME}"', '"RAW_MARKER${COMPOSE_PROFILES}"',
            '"RAW_MARKER' + 'x'*128 + '${X}"', '"RAW_MARKER${X}' + 'y'*129 + '"',
            '"RAW_MARKER${' + 'x'*129 + '}"', '"RAW_MARKER${X}" # trailing',
            '"RAW_MARKER${X}"\n      OTHER: "bad${Y}${Z}"',
        ]:
            with self.subTest(scalar=scalar), self.assertRaises(app.Declined) as err:
                app.trace('web', 'RESULT', project(scalar), [], [], None)
            self.assertNotIn('RAW_MARKER', str(err.exception))
