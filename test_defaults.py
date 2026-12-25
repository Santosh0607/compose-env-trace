"""Source provenance and value-free output for literal interpolation fallbacks."""
import itertools
import json
import unittest

import compose_env_trace as t


def run(expression, inputs=(), shell=None):
    src = 'services:\n  db:\n    image: busybox\n    environment:\n      OUT: ' + expression + '\n'
    return t.trace('db', 'OUT', src, [], inputs, shell)


class Defaults(unittest.TestCase):
    def test_truth_table_and_redaction(self):
        for op, default, inp, q in itertools.product(('-', ':-'), ('', 'NEVER_PRINT_FALLBACK'), (None, '', 'NEVER_PRINT_INPUT'), ('', '"')):
            with self.subTest(op=op, default=bool(default), input=inp is not None, quoted=bool(q)):
                token = q + '${MODE' + op + default + '}' + q
                report = run(token, [] if inp is None else ['MODE=' + inp])
                used = inp is None or (op == ':-' and inp == '')
                expected = default if used else inp
                e = report['interpolation']
                self.assertEqual(report['result'], 'nonempty' if expected else 'empty')
                self.assertEqual(e['default_used'], used)
                self.assertEqual(e['status'], ('defaulted-missing' if inp is None else 'defaulted-empty') if used else 'resolved')
                rendered = json.dumps(report) + t.human(report)
                self.assertNotIn('NEVER_PRINT_FALLBACK', rendered)
                self.assertNotIn('NEVER_PRINT_INPUT', rendered)

    def test_highest_precedence_empty_and_null_source(self):
        for token, used in [('${MODE:-X}', True), ('${MODE-X}', False)]:
            r = run(token, ['MODE=HIDDEN'], 'MODE=\n')
            self.assertEqual(r['interpolation']['from'], {'source':'shell-snapshot','line':1,'state':'empty'})
            self.assertEqual(r['interpolation']['shadowed'][0]['source'], 'input[1]')
            self.assertEqual(r['interpolation']['default_used'], used)
            self.assertIn('inline fallback' if used else 'kept the explicit empty input', t.human(r))
        self.assertIsNone(run('${MODE:-X}')['interpolation']['from'])

    def test_refused_grammar_does_not_echo_supplied_text(self):
        for token in ['${MODE:-${SECRET_NESTED}}','${MODE:-SECRET #comment}', '${MODE:-SECRET:colon}',
                      '${MODE:-"SECRET_QUOTED"}', '${MODE-SECRET\\n}','${MODE:-x y}', '${MODE:+SECRET}',
                      '${MODE:?SECRET}', '${MODE:-'+'x'*129+'}', '${COMPOSE_PROJECT_NAME:-SECRET}']:
            with self.subTest(token=token), self.assertRaises(t.Declined) as ctx:
                run(token)
            self.assertNotIn('SECRET', str(ctx.exception))

    def test_ambiguous_looking_fallback_is_string_not_yaml(self):
        for word, q in itertools.product(('null','OFF','true','0','01','.inf','2026-12-25','-1','blue,red','@path','a/b+c','x'*128), ('','"')):
            r=run(q + '${MODE:-' + word + '}' + q)
            self.assertEqual(r['result'], 'nonempty')
            self.assertEqual(r['interpolation']['status'], 'defaulted-missing')
            if len(word) > 20:
                self.assertNotIn(word, json.dumps(r))
