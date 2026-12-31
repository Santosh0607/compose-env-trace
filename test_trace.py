"""Only invented values; CLI tests use isolated private temporary files."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import compose_env_trace as t

BIN = Path(__file__).with_name("compose_env_trace.py")
EX = Path(__file__).with_name("examples")
C = (EX / "compose.yaml").read_text()
FILES = [(k, (EX / k).read_text()) for k in ("base.env", "dev.env")]
CANARY = "FICTIONAL_MARKER_9C875A19"


def run(key="MODE", project=C, files=FILES, inputs=(), shell=None):
    return t.trace("web", key, project, files, inputs, shell)


class Trace(unittest.TestCase):
    def test_missing_interpolation_beats_nonempty_runtime(self):
        r = run()
        self.assertEqual(r["result"], "empty")
        self.assertEqual(r["winner"], {"source":"compose","line":8,"state":"empty","kind":"reference"})
        self.assertEqual(r["interpolation"]["status"], "missing-input")
        self.assertEqual([s["source"] for s in r["shadowed"]], ["runtime[2]", "runtime[1]"])

    def test_declared_empty_is_not_missing(self):
        r = run(inputs=["# comment\nMODE=\n"])
        self.assertEqual(r["result"], "empty")
        self.assertEqual(r["interpolation"]["from"], {"source":"input[1]","line":2,"state":"empty"})

    def test_last_supplied_interpolation_wins(self):
        r = run(inputs=["MODE=one", "MODE=", "MODE=three"])
        self.assertEqual(r["interpolation"]["from"]["source"], "input[3]")
        self.assertEqual([x["source"] for x in r["interpolation"]["shadowed"]], ["input[2]", "input[1]"])

    def test_shell_snapshot_wins_even_when_empty(self):
        r = run(inputs=["MODE=pretend"], shell="MODE=")
        self.assertEqual(r["result"], "empty")
        self.assertEqual(r["interpolation"]["from"]["source"], "shell-snapshot")

    def test_indirect_name(self):
        r = run(project=C.replace("MODE: \x24{MODE}", "MODE: \x24{FLAVOR}"),
                inputs=["MODE=ignored", "FLAVOR="])
        self.assertEqual(r["interpolation"]["from"]["source"], "input[2]")

    def test_runtime_order_and_lines(self):
        r = run(key="COLOR")
        self.assertEqual(r["winner"], {"source":"runtime[2]","line":2,"state":"nonempty"})
        self.assertEqual(len(r["shadowed"]), 1)

    def test_removing_redundant_mapping(self):
        r = run(project=C.replace("      MODE: \x24{MODE}\n", ""))
        self.assertEqual(r["winner"]["source"], "runtime[2]")

    def test_literal_and_empty(self):
        self.assertEqual(run(key="BADGE")["result"], "nonempty")
        self.assertEqual(run(key="EMPTY")["result"], "empty")
        self.assertIsNone(run(key="BADGE")["interpolation"])

    def test_inputs_alone_do_not_enter_container(self):
        self.assertEqual(run(key="EXTRA", inputs=["EXTRA=anything"], shell="EXTRA=")["result"], "not-declared")

    def test_reversed_files_rejected(self):
        with self.assertRaises(t.Declined):
            run(files=list(reversed(FILES)))

    def test_duplicate_keys_are_not_guessed(self):
        for project in [C + "      MODE: \"twice\"\n", C + "    image: busybox\n"]:
            with self.subTest(project=project), self.assertRaises(t.Declined):
                run(project=project)
        with self.assertRaises(t.Declined):
            run(inputs=["MODE=one\nMODE=two"])

    def test_general_yaml_and_interpolation_fail_closed(self):
        for token in ["TRUE", "null", "", "'literal'", '"back\\slash"', '"a\nb"', "123",
                      ">", "|", "&anchor foo", "*alias", "dollar$", "\x24{X:-\x24{NESTED}}",
                      "\x24\x24KEY", "!override []", "{}", "[]", "unquoted #comment"]:
            with self.subTest(token=token), self.assertRaises(t.Declined):
                run(project=C.replace('"demo"', token))

    def test_other_unmodeled_project_structures(self):
        for project in ["include:\n  - sub.yaml\n" + C, C + "    volumes:\n      - ./x:/y",
                        C + "  another:\n    image: busybox", C.replace("dev.env", "../dev.env"),
                        C.replace("dev.env", "base.env"), C.replace("  web:", "  *alias:"),
                        C.replace("    env_file:", "    extends:")]:
            with self.subTest(project=project), self.assertRaises(t.Declined):
                run(project=project)

    def test_unsupported_dotenv_entries(self):
        for s in ["export MODE=x", "MODE='value'", "MODE=123 # comment", "KEY", "MODE=$OTHER"]:
            with self.subTest(s=s), self.assertRaises(t.Declined):
                run(inputs=[s])

    def test_working_directory_interpolation_is_not_guessed(self):
        # Compose can derive PWD independently of supplied env-file variables.
        # A blank snapshot is not proof PWD is empty in the Compose model.
        for scalar in ('${PWD}', '"${PWD}"', '${PWD-FAKE_FALLBACK}',
                       '"${PWD:-FAKE_FALLBACK}"', '"prefix${PWD}"', '"${PWD}/child"'):
            project = ("services:\n  web:\n    image: busybox\n    environment:\n"
                       "      RESULT: " + scalar + "\n      OTHER: \"literal\"\n")
            for inputs, shell in (([], None), (["PWD="], None), (["PWD=" + CANARY], None),
                                  ([], "PWD="), ([], "PWD=" + CANARY)):
                for key in ("RESULT", "OTHER"):
                    with self.subTest(scalar=scalar, key=key), self.assertRaisesRegex(
                            t.Declined, "^compose:5: working-directory interpolation is outside the simulation$"):
                        run(key=key, project=project, files=[], inputs=inputs, shell=shell)

    def test_literal_pwd_and_ordinary_reference_still_work(self):
        project = ("services:\n  web:\n    image: busybox\n    environment:\n"
                   '      PWD: "container-only"\n      RESULT: "${MODE}"\n')
        for key in ("PWD", "RESULT"):
            report = run(key=key, project=project, files=[], inputs=["PWD=" + CANARY, "MODE=demo"])
            self.assertEqual(report["result"], "nonempty")
            self.assertNotIn(CANARY, repr(report))

    def test_more_than_one_byte_state_never_saved(self):
        r = run(inputs=["MODE=" + CANARY],shell="MODE=" + CANARY)
        self.assertNotIn(CANARY, repr(r))
        self.assertNotIn(CANARY, t.human(r))


class CLI(unittest.TestCase):
    def invoke(self, args, env=None):
        return subprocess.run([sys.executable, "-B", str(BIN), *map(str,args)],
                              capture_output=True, text=True, env=env)

    def main_args(self):
        return [EX/"compose.yaml", "web", "MODE", "--runtime", EX/"base.env",
                "--runtime", EX/"dev.env"]

    def test_json_no_external_env(self):
        p = self.invoke([*self.main_args(), "--json"], env={**os.environ, "MODE":CANARY})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["interpolation"]["status"], "missing-input")
        self.assertNotIn(CANARY,p.stdout+p.stderr)

    def test_human_redaction(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / CANARY
            f.write_text("MODE="+CANARY)
            for fmt in [[],["--json"]]:
                p = self.invoke([*self.main_args(), "--input", f, *fmt])
                self.assertEqual(p.returncode, 0)
                self.assertIn("input[1]", p.stdout)
                self.assertNotIn(CANARY, p.stdout+p.stderr)
                self.assertNotIn(str(f), p.stdout+p.stderr)

    def test_cli_errors_do_not_echo_values_or_paths(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / CANARY
            for payload in [b"MODE=unexpected secret_"+CANARY.encode(), b"\xff", b"x"*131073,
                            b"\tMODE="+CANARY.encode(), b"\x00", b"\xef\xbb\xbfMODE=hello"]:
                bad.write_bytes(payload)
                p = self.invoke([*self.main_args(), "--input", bad])
                self.assertEqual((p.returncode,p.stdout), (2, ""))
                self.assertNotIn(CANARY, p.stderr)
                self.assertNotIn(str(bad), p.stderr)
                self.assertNotIn("Traceback",p.stderr)
            for tail in [["--input", Path(d)/("missing_"+CANARY)], ["--unknown-"+CANARY]]:
                p = self.invoke([*self.main_args(), *tail])
                self.assertEqual(p.returncode, 2)
                self.assertNotIn(CANARY, p.stdout+p.stderr)

    def test_malformed_compose_does_not_echo_syntax_or_raw_line(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"example.yaml"
            f.write_text(C.replace('"demo"', "!"+CANARY))
            args=self.main_args()
            args[0]=f
            p=self.invoke(args)
            self.assertEqual(p.returncode, 2)
            self.assertIn("compose:9",p.stderr)
            self.assertNotIn(CANARY,p.stderr)

    def test_serializable_and_crlf(self):
        with tempfile.TemporaryDirectory() as d:
            pth = Path(d)/"cfg.yml"
            pth.write_bytes(C.replace("\n","\r\n").encode())
            p=self.invoke([pth, *self.main_args()[1:], "--json", "--shell-snapshot", EX/"shell.txt"])
            self.assertEqual(p.returncode,0)
            self.assertEqual(json.loads(p.stdout)["result"],"nonempty")

    def test_compose_supplied_name_is_never_reported_as_missing(self):
        # Even an unselected field must be checked: unsupported syntax declines
        # the entire trace. Error locations are safe; path and values are not.
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / CANARY
            for token in ("${COMPOSE_PROJECT_NAME}", '"${COMPOSE_PROJECT_NAME}"'):
                project.write_text("services:\n  web:\n    image: busybox\n    environment:\n"
                                   "      GROUP: " + token + "\n"
                                   '      LABEL: "' + CANARY + '"\n')
                for key in ("GROUP", "LABEL"):
                    for fmt in ([], ["--json"]):
                        with self.subTest(token=token, key=key, fmt=fmt):
                            p = self.invoke([project, "web", key, *fmt])
                            self.assertEqual((p.returncode, p.stdout), (2, ""))
                            self.assertIn("compose:5", p.stderr)
                            self.assertNotIn(CANARY, p.stderr)
                            self.assertNotIn(str(project), p.stderr)

    def test_explicit_project_name_input_cannot_make_a_reference_supported(self):
        # A project name can depend on CLI options and normalization in addition
        # to env-file / shell precedence. A supplied string is not proof.
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "compose.yaml"
            inputs = Path(tmp) / CANARY
            project.write_text("services:\n  web:\n    image: busybox\n    environment:\n"
                               '      GROUP: "${COMPOSE_PROJECT_NAME}"\n')
            for value in ("", CANARY):
                inputs.write_text("COMPOSE_PROJECT_NAME=" + value + "\n")
                for opt in ("--input", "--shell-snapshot"):
                    with self.subTest(empty=not value, opt=opt):
                        p = self.invoke([project, "web", "GROUP", opt, inputs, "--json"])
                        self.assertEqual((p.returncode, p.stdout), (2, ""))
                        self.assertIn("compose:5", p.stderr)
                        self.assertNotIn(CANARY, p.stderr)
                        self.assertNotIn(str(inputs), p.stderr)

    def test_project_name_literal_and_ordinary_references_still_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "compose.yaml"
            project.write_text("services:\n  web:\n    image: busybox\n    environment:\n"
                               '      COMPOSE_PROJECT_NAME: "container-only"\n'
                               '      GROUP: "${GROUP_NAME}"\n')
            for key, state in (("COMPOSE_PROJECT_NAME", "nonempty"), ("GROUP", "empty")):
                p = self.invoke([project, "web", key, "--json"], env={})
                self.assertEqual(p.returncode, 0, p.stderr)
                report = json.loads(p.stdout)
                self.assertEqual(report["result"], state)
                self.assertNotIn("container-only", p.stdout + p.stderr)
                if key == "GROUP":
                    self.assertEqual(report["interpolation"]["status"], "missing-input")

    def test_working_directory_reference_cli_declines_without_a_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / ("compose_" + CANARY + ".yaml")
            snapshot = Path(tmp) / ("snapshot_" + CANARY)
            for scalar in ('${PWD}', '"${PWD:-' + CANARY + '}"', '"' + CANARY + '${PWD}"'):
                project.write_text("services:\n  web:\n    image: busybox\n    environment:\n"
                                   "      RESULT: " + scalar + "\n")
                for supplied in ("", CANARY):
                    snapshot.write_text("PWD=" + supplied + "\n")
                    for fmt in ([], ["--json"]):
                        p = self.invoke([project, "web", "RESULT", "--shell-snapshot", snapshot, *fmt])
                        self.assertEqual((p.returncode, p.stdout), (2, ""))
                        self.assertEqual(p.stderr, "Cannot trace: compose:5: working-directory interpolation is outside the simulation.\n")

    def test_control_inputs_and_unsupported_image_rejected(self):
        for name in ["COMPOSE_FILE", "COMPOSE_ENV_FILES", "COMPOSE_PROFILES"]:
            with self.subTest(name=name), self.assertRaises(t.Declined):
                run(inputs=[name+"=x"])
        with self.assertRaises(t.Declined):
            run(project=C.replace("busybox:1.36", "bad::"))

    def test_unquoted_env_file_must_be_unambiguously_a_filename(self):
        for token in ("true", "FALSE", "Null", "123", "-1", "0b101", "0o_10",
                      "0xFF", "1__2", "01_", ".5", "-.5", "1e-400", "1e309",
                      ".NaN", "-.Inf", "1600-1-1", "-"):
            for clause, line in ((token, 4), ("\n      - " + token, 5)):
                project = "services:\n  web:\n    image: busybox\n    env_file:" + (
                    clause if line == 5 else " " + clause)
                with self.subTest(token=token, line=line), self.assertRaisesRegex(
                        t.Declined, f"^compose:{line}: ambiguous unquoted service env filename$"):
                    run(project=project, files=[(token, "MODE=" + CANARY)])

    def test_ordinary_env_filenames_still_trace(self):
        for name in (".env", "base.env", "123.env", "true.env", "001runtime",
                     "yes", "On", "tRuE", "_1", "1.2.3"):
            for clause in (" " + name, "\n      - " + name):
                project = "services:\n  web:\n    image: busybox\n    env_file:" + clause
                with self.subTest(clause=clause):
                    r = run(project=project, files=[(name, "MODE=" + CANARY)])
                    self.assertEqual(r["winner"], {"source":"runtime[1]", "line":1, "state":"nonempty"})

    def test_quoted_env_file_basenames(self):
        # Docker documents env_file: "webapp.env"; quotes make typed scalars strings.
        for name in ("webapp.env", ".env", "true", "123"):
            for quote in ('"', "'"):
                token = quote + name + quote
                for clause in (" " + token, "\n      - " + token):
                    project = "services:\n  web:\n    image: busybox\n    env_file:" + clause
                    with self.subTest(name=name, clause=clause):
                        r = run(project=project, files=[(name, "MODE=" + CANARY)])
                        self.assertEqual(r["winner"], {"source":"runtime[1]", "line":1, "state":"nonempty"})

    def test_quote_spelling_does_not_change_runtime_order_or_make_a_second_file(self):
        project = C.replace("- base.env", '- "base.env"').replace("- dev.env", "- 'dev.env'")
        self.assertEqual(run(project=project), run())
        with self.assertRaisesRegex(t.Declined, "duplicate or excessive"):
            run(project=project.replace("dev.env", "base.env"))
        with self.assertRaisesRegex(t.Declined, "declared basename order"):
            run(project=project, files=FILES[::-1])

    def test_quoted_env_file_subset_rejects_nonliteral_or_nonbasename(self):
        for token in ('""', "''", '".."', '"."', '"./webapp.env"', "'etc/base.env'",
                      '"a b"', r'"x\ny"', '"$MODE"', "'\x24{MODE}'", '"bad', "bad'",
                      '"a\'', "'a\"", "'a''b'", '"a" # comment', '"' + "a"*121 + '"'):
            project = "services:\n  web:\n    image: busybox\n    env_file: " + token
            with self.subTest(token=token), self.assertRaisesRegex(
                    t.Declined, "^compose:4: only simple service env filenames supported$"):
                run(project=project, files=[])

    def test_typed_env_file_cli_declines_without_a_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / CANARY
            for name in ("true", "123"):
                runtime = Path(tmp) / name
                runtime.write_text("MODE=" + CANARY)
                for clause, line in ((" " + name, 4), ("\n      - " + name, 5)):
                    project.write_text("services:\n  web:\n    image: busybox\n    env_file:" + clause + "\n")
                    for fmt in ([], ["--json"]):
                        p = self.invoke([project, "web", "MODE", "--runtime", runtime, *fmt])
                        self.assertEqual((p.returncode, p.stdout), (2, ""))
                        self.assertEqual(p.stderr, f"Cannot trace: compose:{line}: ambiguous unquoted service env filename.\n")

    def test_absent_runtime_never_loaded_automatically(self):
        p = self.invoke([EX/"compose.yaml", "web","MODE"])
        self.assertEqual((p.returncode,p.stdout), (2,""))

    def test_directory_not_accepted_as_file(self):
        self.assertEqual(self.invoke([*self.main_args(),"--input",EX]).returncode,2)


if __name__ == "__main__":
    unittest.main()
