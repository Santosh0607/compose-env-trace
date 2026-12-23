#!/usr/bin/env python3
"""Compare fixed synthetic cases against the real Compose config renderer. POSIX only."""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

TARGET = "DEMO_RESULT"
TRACE = Path(__file__).resolve().with_name("compose_env_trace.py")


@dataclass(frozen=True)
class Case:
    name: str
    yaml: str | None
    files: tuple                 # two service env_file entries; None = key absent
    inputs: tuple                # variable supplied through --env-file(s)
    shell: str | None
    value: str | None            # expected exact effective value; None = key absent
    winner: str | None           # Compose-level provenance (verified from known layout)
    shadow: tuple = ()
    iwin: str | None = None      # selected interpolation source
    ishadow: tuple = ()
    reference: str = TARGET


R1, R2, C, I1, I2, S = "runtime[1]", "runtime[2]", "compose", "input[1]", "input[2]", "shell-snapshot"
REF = "$" + "{DEMO_RESULT}"
CASES = (
    Case("last-runtime", None, ("first","second"), (), None, "second", R2, (R1,)),
    Case("last-runtime-empty", None, ("first",""), (), None, "", R2, (R1,)),
    Case("runtime-only-not-interpolation", REF, ("first","second"), (), None, "", C, (R2,R1)),
    Case("explicit-input-empty", REF, ("first",None), ("",), None, "", C, (R1,), I1),
    Case("last-input", REF, ("first","second"), ("input1","input2"), None, "input2", C, (R2,R1), I2, (I1,)),
    Case("shell-over-inputs", REF, (None,"second"), ("input1","input2"), "shellmark",
         "shellmark", C, (R2,), S, (I2,I1)),
    Case("empty-shell-over-input", REF, (None,None), ("input1",), "", "", C, (), S, (I1,)),
    Case("literal-over-every-layer", '"literal"', ("first","second"), ("filemark",), "shellmark",
         "literal", C, (R2,R1)),
    Case("empty-literal-over-runtime", '""', ("first", None), (), None, "", C, (R1,)),
    Case("different-reference", '"'+ '$'+'{DEMO_SOURCE}"', ("first",None), ("viafile",), None,
         "viafile", C, (R1,), I1, (), "DEMO_SOURCE"),
    Case("first-input-if-second-omits", REF, (None,None), ("kept", None), None,
         "kept", C, (), I1),
    Case("input-not-injected", None,(None,None),("filemark",),"shellmark",None,None),
)


class Failure(Exception):
    """Errors use fixed diagnostic labels only."""


def build(project, case):
    source = """services:
  web:
    image: busybox:1.36
    env_file:
      - base.env
      - last.env
    environment:
"""
    source += ("      " + TARGET + ": " + case.yaml if case.yaml is not None else
               '      DEMO_OTHER: "fixed"') + "\n"
    (project / "compose.yaml").write_text(source, encoding="utf-8")
    def write(filename, key, v):
        # Stable line numbers; even absent definitions get an unrelated second line.
        line = "DEMO_PADDING=marker" if v is None else key + "=" + v
        (project / filename).write_text("# synthetic test\n" + line + "\n", encoding="utf-8")
    trace = [sys.executable, "-B", str(TRACE), "compose.yaml", "web", TARGET, "--json"]
    compose = ["-p","paritydemo","-f","compose.yaml"]
    for filename,v in zip(("base.env","last.env"),case.files):
        write(filename, TARGET, v)
        trace += ["--runtime",filename]
    for i,v in enumerate(case.inputs,1):
        filename=f"input{i}.env"
        write(filename,case.reference,v)
        trace += ["--input",filename]
        compose += ["--env-file",filename]
    if case.shell is not None:
        write("shell.fixture",case.reference,case.shell)
        trace += ["--shell-snapshot","shell.fixture"]
    return trace, compose + ["config","--format","json"]


def isolated_env(project, case=None):
    # Never inherit user variables, Compose controls, HOME, Docker config or a usable socket.
    return {"PATH":os.defpath, "HOME":str(project), "DOCKER_CONFIG":str(project/"docker-home"),
            "DOCKER_HOST":"unix://" + str(project/"no-engine.sock"), "LANG":"C", "LC_ALL":"C",
            **({case.reference:case.shell} if case and case.shell is not None else {})}


def run(args, cwd, env):
    try:
        p = subprocess.run(args,cwd=cwd,env=env,stdin=subprocess.DEVNULL,
                           capture_output=True,timeout=20,check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise Failure("command unavailable or timed out") from None
    if p.returncode != 0:
        raise Failure("command returned nonzero")
    return p.stdout


def read_json(data):
    try:
        value = json.loads(data)
        if not isinstance(value,dict):
            raise ValueError()
        return value
    except (ValueError, UnicodeError, TypeError):
        raise Failure("unexpected JSON output") from None


def loc(row):
    if row is None:
        return None
    return (row["source"], row["line"])


def expected_loc(role):
    return (role,8 if role==C else 2) if role is not None else None


def compare(case, model, trace):
    """Compose checks effective value only; tracer origin/line checked against the fixture."""
    try:
        # Our fixture always defines DEMO_OTHER or DEMO_RESULT in YAML.
        env = model["services"]["web"]["environment"]
        if not isinstance(env,dict):
            return ["invalid Compose environment"]
        errs=[]
        if case.value is None:
            if TARGET in env:
                errs.append("expected no container declaration")
        elif TARGET not in env or not isinstance(env[TARGET],str) or env[TARGET] != case.value:
            errs.append("effective value differs")
        result = "not-declared" if case.value is None else "empty" if case.value=="" else "nonempty"
        if trace["service"]!="web" or trace["key"]!=TARGET or trace["result"]!=result:
            errs.append("trace result differs")
        if loc(trace["winner"])!=expected_loc(case.winner):
            errs.append("winning location differs")
        if [loc(r) for r in trace["shadowed"]] != [expected_loc(s) for s in case.shadow]:
            errs.append("override chain differs")
        inter=trace["interpolation"]
        if case.yaml is not None and "$" in case.yaml:
            if inter is None or inter["status"]!=("resolved" if case.iwin else "missing-input"):
                errs.append("interpolation status differs")
            if inter is None or loc(inter["from"])!=expected_loc(case.iwin):
                errs.append("interpolation source differs")
            if inter is None or [loc(r) for r in inter["shadowed"]] != [expected_loc(s) for s in case.ishadow]:
                errs.append("interpolation overrides differ")
        elif inter is not None:
            errs.append("unexpected interpolation")
        return errs
    except (TypeError, KeyError, IndexError):
        return ["unexpected response shape"]


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--standalone",metavar="BINARY",help="trusted Compose v2 standalone executable; otherwise docker compose")
    opts=parser.parse_args(argv)
    found = (shutil.which(opts.standalone) if opts.standalone else shutil.which("docker"))
    if not found:
        print("UNEXECUTED: no Compose executable found. No parity claim.")
        return 77
    prefix=[str(Path(found).resolve())] + ([] if opts.standalone else ["compose"])
    with tempfile.TemporaryDirectory(prefix="compose-parity-") as tmp:
        root=Path(tmp)
        try:
            raw_version=run(prefix+["version","--short"],root,isolated_env(root)).decode("ascii").strip()
            if not re.fullmatch(r"v?\d+\.\d+\.\d+(?:[-+][A-Za-z0-9._-]+)?", raw_version):
                raise Failure("unrecognized version")
        except (Failure, UnicodeError):
            print("UNEXECUTED: Compose unavailable in clean test environment. No parity claim.")
            return 77
        print("Renderer: Docker Compose", raw_version, "(config only; no daemon or containers)")
        errors=0
        for case in CASES:
            project=root/case.name
            project.mkdir()
            trace_cmd, compose_args=build(project,case)
            try:
                trace=read_json(run(trace_cmd,project,isolated_env(project)))
                rendered=read_json(run(prefix+compose_args,project,isolated_env(project,case)))
                reasons=compare(case,rendered,trace)
            except Failure as err:
                reasons=[str(err)]
            print(("FAIL" if reasons else "PASS"),case.name,": "+", ".join(reasons) if reasons else "")
            errors+=bool(reasons)
        print(f"{len(CASES)-errors}/{len(CASES)} supported synthetic cases matched")
        return int(bool(errors))


if __name__=="__main__":
    raise SystemExit(main())

