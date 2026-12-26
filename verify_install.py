"""Offline build and installed-command smoke test. Requires setuptools and venv with pip."""
import importlib.metadata as metadata
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import unquote, urlsplit
import zipfile

BASE = Path(__file__).resolve().parent
VERSION = "0.3.0"
MODULE = "compose_env_trace.py"
EXAMPLES = ["compose.yaml", "base.env", "dev.env", "interpolation.env", "shell.txt", "connection.yaml", "blank-password.env"]
SOURCES = [MODULE, "pyproject.toml", "README.md", "MANIFEST.in", "LICENSE", "CONTRIBUTING.md", "docs/nonempty-fallback.md", "test_trace.py",
           "test_parity.py", "test_defaults.py", "test_composites.py", "parity_composites.py", "parity.py", "parity_defaults.py", "verify_install.py", "TEST-RESULTS.txt",
           "PARITY-RESULTS.txt"] + ["examples/" + n for n in EXAMPLES]
ARTIFACTS = {"PKG-INFO", "setup.cfg", *{"compose_env_trace.egg-info/" + n for n in
    ("PKG-INFO", "SOURCES.txt", "dependency_links.txt", "entry_points.txt", "top_level.txt")}}

def run(args, cwd, env, rc=0):
    r = subprocess.run([str(a) for a in args], cwd=cwd, env=env, capture_output=True, text=True)
    if r.returncode != rc:
        # The build only uses the checked-in code and invented fixtures. Do not dump streams:
        # this test specifically checks the installed CLI's error redaction.
        raise RuntimeError(f"unexpected status {r.returncode} (expected {rc}): {Path(args[0]).name}")
    return r

def require(value, label):
    if not value:
        raise AssertionError(label)
    print("PASS", label)

def verify(out):
    out = out.resolve()
    if not out.is_dir() or any(out.iterdir()):
        raise ValueError("Choose an existing empty output directory")
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        src, restore, caller, home = [t / n for n in ("src","restore","caller","home")]
        for p in (src,restore,caller,home): p.mkdir()
        # Copy only the reviewed project inputs; add decoys inside this throwaway build tree.
        for n in SOURCES:
            (src/n).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BASE/n, src/n)
        marker = "TEST_ONLY_" + "PRIVATE_VALUE"
        for n in (".env","examples/private.env","scratch-notes.txt","not_a_module_to_ship.py"):
            (src/n).write_text("TOKEN=" + marker + "\n", encoding="utf-8")
        env = {"PATH":os.defpath,"HOME":str(home),"PYTHONNOUSERSITE":"1",
               "PIP_NO_INDEX":"1","PIP_DISABLE_PIP_VERSION_CHECK":"1","LANG":"C",
               "SOURCE_DATE_EPOCH":"1704067200","TMPDIR":str(t)}
        # Use the declared PEP 517 build hook without fetching an isolated build environment.
        run([sys.executable,"-I","-c","import sys; from setuptools.build_meta import build_sdist; build_sdist(sys.argv[1])",out], src, env)
        (sdist,) = out.glob("*.tar.gz")
        with tarfile.open(sdist) as pkg:
            members = {}
            for m in pkg.getmembers():
                if m.isdir(): continue
                parts = Path(m.name).parts
                if not m.isfile() or not parts or parts[0] != "compose_env_trace-" + VERSION or ".." in parts:
                    raise ValueError("unexpected sdist member")
                name = "/".join(parts[1:])
                if name in members: raise ValueError("duplicate sdist member")
                members[name] = pkg.extractfile(m).read()
            require(set(members) == set(SOURCES) | ARTIFACTS,"sdist contains only reviewed sources, fixtures and declared metadata")
            require(all(members[name] == (BASE/name).read_bytes() for name in SOURCES),
                    "sdist reviewed source and documentation bytes match the checkout")
            # README uses simple inline links; local files in those links must ship too.
            links = re.findall(r"\[[^\]\n]+\]\(([^)\s]+)\)", members["README.md"].decode("utf-8"))
            local_paths = {unquote(u.path) for link in links for u in [urlsplit(link)]
                           if not u.scheme and not u.netloc and u.path and not u.path.startswith("/")}
            require(local_paths <= members.keys(), "all relative README file links resolve inside the sdist")
            require(all(marker.encode() not in data for data in members.values()),"synthetic decoy strings excluded from sdist")
            for name,data in members.items():
                dest=restore/name
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(data)
        run([sys.executable,"-I","-c","import sys; from setuptools.build_meta import build_wheel; build_wheel(sys.argv[1])",out], restore, env)
        (wheel,) = out.glob("*.whl")
        with zipfile.ZipFile(wheel) as pkg:
            meta = "compose_env_trace-" + VERSION + ".dist-info/"
            require(set(pkg.namelist()) == {MODULE} | {meta+n for n in ["METADATA","RECORD","WHEEL","entry_points.txt","top_level.txt", "licenses/LICENSE"]},"wheel contains only the CLI module and expected metadata")
            require(pkg.read(meta+"licenses/LICENSE") == (BASE/"LICENSE").read_bytes(),"wheel includes the reviewed license text")
            require(pkg.read(MODULE) == (BASE/MODULE).read_bytes(),"installed module payload matches reviewed source")
            md = pkg.read(meta+"METADATA")
            require(b"Requires-Dist:" not in md and b"License-Expression: MIT" in md and b"License-File: LICENSE" in md and b"Private :: Do Not Upload" not in md,"zero runtime dependencies; expected license expression and file")
            require(all(marker.encode() not in pkg.read(n) for n in pkg.namelist()),"synthetic decoy strings excluded from wheel")
        v=t/"venv"
        run([sys.executable,"-I","-m","venv",v], caller, env)
        bindir = v/("Scripts" if os.name=="nt" else "bin")
        py = bindir/("python.exe" if os.name=="nt" else "python")
        cli = bindir/("compose-env-trace.exe" if os.name=="nt" else "compose-env-trace")
        run([py,"-I","-m","pip","--isolated","install","--no-index","--no-deps",wheel], caller, env)
        run([py,"-I","-m","pip","--isolated","check"], caller, env)
        print("PASS wheel installed into clean venv and pip check passed")
        run([py,"-I","-c","import sys,compose_env_trace as c; from pathlib import Path; assert Path(c.__file__).is_relative_to(Path(sys.prefix)); import importlib.metadata as m; assert m.version('compose-env-trace')==sys.argv[1]",VERSION],caller, env)
        print("PASS import resolves under installed venv, outside source tree")
        require("one-service Compose" in run([cli,"--help"],caller,env).stdout,"installed command has working help")
        fixture=caller/"TEST_ONLY_file_location"
        fixture.mkdir()
        comp=fixture/"compose.yaml"
        comp.write_text('services:\n  web:\n    image: busybox\n    env_file: base.env\n    environment:\n      MODE: ${MODE}\n',encoding="utf-8")
        (fixture/"base.env").write_text("MODE="+marker+"\n",encoding="utf-8")
        env["MODE"]=marker
        args=[cli,comp,"web","MODE","--runtime",fixture/"base.env"]
        human=run(args,caller,env)
        machine=run([*args,"--json"],caller,env)
        j=json.loads(machine.stdout)
        require(j["result"]=="empty" and j["winner"]["source"]=="compose" and j["shadowed"][0]["state"]=="nonempty" and j["interpolation"]["status"]=="missing-input", "installed CLI explains empty override and ignores ambient MODE")
        require("Winner: compose:6 (empty)" in human.stdout and "Overrides: runtime[1]:1 (nonempty)" in human.stdout,"human output identifies same source positions")
        (fixture/"base.env").write_text("BROKEN="+marker+" not supported\n",encoding="utf-8")
        bad=run(args,caller,env,rc=2)
        bad_arg=run([cli,"--"+marker],caller,env,rc=2)
        require("Cannot trace:" in bad.stderr and "Invalid invocation" in bad_arg.stderr,"both parse and invocation errors are safe failures")
        for name,r in (("text",human),("JSON",machine),("parse error",bad),("argument error",bad_arg)):
            require(marker not in r.stdout+r.stderr and fixture.name not in r.stdout+r.stderr, f"no value or path marker in {name} output")
        comp.write_text('services:\n  web:\n    image: busybox\n    environment:\n      GROUP: "${COMPOSE_PROJECT_NAME}"\n', encoding="utf-8")
        project_name=run([cli,comp,"web","GROUP","--json"],caller,env,rc=2)
        require(not project_name.stdout and "Cannot trace:" in project_name.stderr and
                fixture.name not in project_name.stderr,
                "installed CLI rejects unsupported project-name reference without a result or path")
        comp.write_text("services:\n  web:\n    image: busybox\n    env_file: true\n", encoding="utf-8")
        typed_path = fixture/"true"
        typed_path.write_text("MODE="+marker+"\n", encoding="utf-8")
        typed = run([cli,comp,"web","MODE","--runtime",typed_path,"--json"],caller,env,rc=2)
        require(not typed.stdout and typed.stderr == "Cannot trace: compose:4: ambiguous unquoted service env filename.\n",
                "installed CLI declines a YAML boolean filename without a result or path")
        # These cases exercise the installed command rather than importing the source.
        blank = fixture/"shell.txt"
        blank.write_text("MODE=\n", encoding="utf-8")
        fallback = "TEST_ONLY_INLINE_FALLBACK"
        for op, snapshot, state, status, used in (
            ("-", [], "nonempty", "defaulted-missing", True),
            ("-", ["--shell-snapshot",blank], "empty", "resolved", False),
            (":-", ["--shell-snapshot",blank], "nonempty", "defaulted-empty", True),
        ):
            comp.write_text('services:\n  web:\n    image: busybox\n    environment:\n      GROUP: "${MODE'+op+fallback+'}"\n', encoding="utf-8")
            cmd=[cli,comp,"web","GROUP",*snapshot]
            result=run([*cmd,"--json"],caller,env)
            human_result=run(cmd,caller,env)
            data=json.loads(result.stdout)
            detail=data["interpolation"]
            require(data["result"]==state and detail["status"]==status and detail["default_used"] is used
                    and detail["from"]==({"source":"shell-snapshot","line":1,"state":"empty"} if snapshot else None),
                    "installed CLI: "+op+" with "+("blank" if snapshot else "missing")+" input")
            require(all(fallback not in output and marker not in output and fixture.name not in output
                        for output in (result.stdout+result.stderr,human_result.stdout+human_result.stderr)),
                    "installed human and JSON output omit fallback, ambient value and path")
        # A nonempty URI need not have a password. Exercise the installed binary.
        comp.write_text('services:\n  web:\n    image: busybox\n    environment:\n      URL: "postgresql://demo:${READ_KEY}@db/app"\n', encoding="utf-8")
        for supplied, state in [(None, None), ("", "empty"), (marker, "nonempty")]:
            cmd = [cli, comp, "web", "URL"]
            if supplied is not None:
                blank.write_text("READ_KEY="+supplied+"\n", encoding="utf-8")
                cmd += ["--input", blank]
            machine = run([*cmd, "--json"], caller, env)
            human = run(cmd, caller, env)
            data = json.loads(machine.stdout)
            part = data["interpolation"]
            require(data["result"] == "nonempty" and data["winner"]["kind"] == "composite"
                    and part["literal_text_present"] is True
                    and part["status"] == ("missing-input" if state is None else "resolved")
                    and part["from"] == (None if state is None else {"source":"input[1]", "line":1, "state":state}),
                    "installed command distinguishes " + str(state or "missing") + " segment from nonempty result")
            require(all(s not in machine.stdout+machine.stderr+human.stdout+human.stderr
                        for s in ("postgresql", "@db/app", marker, fixture.name, "READ_KEY")),
                    "installed outputs omit URI parts, source name, value and path")
        print("Built from restored sdist:", wheel.name)
        print("Python:",sys.version.split()[0], "setuptools:",metadata.version("setuptools"))

if __name__=="__main__":
    if len(sys.argv)!=2: raise SystemExit("Usage: python verify_install.py EXISTING_EMPTY_DIRECTORY")
    verify(Path(sys.argv[1]))

