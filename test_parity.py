"""Regression and negative-control tests for the independent parity comparator."""
import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import parity as p


def row(role,line):
    return {"source":role,"line":line}


def golden():
    # Hand-authored expectation, not obtained from the trace implementation.
    case=next(c for c in p.CASES if c.name=="shell-over-inputs")
    trace={"service":"web","key":"DEMO_RESULT","result":"nonempty",
           "winner":row("compose",8),"shadowed":[row("runtime[2]",2)],
           "interpolation":{"status":"resolved","from":row("shell-snapshot",2),
                            "shadowed":[row("input[2]",2),row("input[1]",2)]}}
    rendered={"services":{"web":{"environment":{"DEMO_RESULT":"shellmark"}}}}
    return case,rendered,trace


class Comparator(unittest.TestCase):
    def test_documented_control(self):
        self.assertEqual(p.compare(*golden()),[])

    def test_equal_state_wrong_value_still_fails(self):
        c,m,t=golden()
        m["services"]["web"]["environment"][p.TARGET]="input2"
        self.assertIn("effective value differs",p.compare(c,m,t))

    def test_wrong_winner_and_line(self):
        c,m,t=golden()
        for role,line in [("runtime[2]",2),("compose",7)]:
            local=copy.deepcopy(t)
            local["winner"]=row(role,line)
            self.assertIn("winning location differs",p.compare(c,m,local))

    def test_interpolation_precedence_not_interchangeable(self):
        c,m,t=golden()
        t["interpolation"]["shadowed"].reverse()
        self.assertIn("interpolation overrides differ",p.compare(c,m,t))
        t["interpolation"]["from"]=row("input[2]",2)
        self.assertIn("interpolation source differs",p.compare(c,m,t))

    def test_missing_and_explicit_empty_are_different(self):
        c=next(c for c in p.CASES if c.name=="input-not-injected")
        t={"service":"web","key":p.TARGET,"result":"not-declared",
           "winner":None,"shadowed":[],"interpolation":None}
        m={"services":{"web":{"environment":{}}}}
        self.assertEqual(p.compare(c,m,t),[])
        for value in ["",None]:
            m["services"]["web"]["environment"][p.TARGET]=value
            self.assertIn("expected no container declaration",p.compare(c,m,t))

    def test_json_null_not_empty_string(self):
        c=next(c for c in p.CASES if c.name=="explicit-input-empty")
        t={"service":"web","key":p.TARGET,"result":"empty","winner":row("compose",8),
           "shadowed":[row("runtime[1]",2)],"interpolation":{"status":"resolved",
           "from":row("input[1]",2),"shadowed":[]}}
        m={"services":{"web":{"environment":{p.TARGET:""}}}}
        self.assertEqual(p.compare(c,m,t),[])
        m["services"]["web"]["environment"][p.TARGET]=None
        self.assertIn("effective value differs",p.compare(c,m,t))
        t["interpolation"]["status"]="missing-input"
        self.assertIn("interpolation status differs",p.compare(c,m,t))

    def test_invalid_input_does_not_echo_raw_text(self):
        c,m,t=golden()
        m["services"]["web"]["environment"]="DEMO_HIDDEN"
        self.assertEqual(p.compare(c,m,t),["invalid Compose environment"])
        with self.assertRaisesRegex(p.Failure,"^unexpected JSON output$"):
            p.read_json(b"DEMO_HIDDEN")

    def test_fixture_commands_are_config_only(self):
        for c in p.CASES:
            with self.subTest(c=c.name),tempfile.TemporaryDirectory() as d:
                root=Path(d)
                trace,args=p.build(root,c)
                self.assertEqual(args[-3:],["config","--format","json"])
                self.assertNotIn("up",args)
                self.assertNotIn("run",args)
                self.assertNotIn("pull",args)
                self.assertNotIn("build",args)
                self.assertIn("--json",trace)

    def test_no_ambient_env_or_socket(self):
        with patch.dict(os.environ,{"DEMO_RESULT":"inherited-canary","DOCKER_HOST":"bad","OTHER_SECRET":"sentinel"}):
            with tempfile.TemporaryDirectory() as d:
                root=Path(d)
                env=p.isolated_env(root)
                self.assertNotIn("DEMO_RESULT",env)
                self.assertNotIn("OTHER_SECRET",env)
                self.assertEqual(env["HOME"],str(root))
                self.assertTrue(env["DOCKER_HOST"].endswith("/no-engine.sock"))
                self.assertFalse((root/"no-engine.sock").exists())

    def test_unique_names_and_no_duplicate_case(self):
        self.assertEqual(len(p.CASES),len(set(x.name for x in p.CASES)))


if __name__=="__main__":
    unittest.main()
