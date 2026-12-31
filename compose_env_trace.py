#!/usr/bin/env python3
"""Explain a constrained Docker Compose environment without printing values."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys
from dataclasses import dataclass

LIMIT = 131072
MAX_FILES = 16
KEY = r"[A-Za-z_][A-Za-z0-9_]{0,127}"
NAME = r"[A-Za-z_][A-Za-z0-9_.-]{0,127}"
FILE = r"[A-Za-z0-9_.-]{1,120}"
LITERAL = r"[A-Za-z0-9 _.,/@:+-]*"
RESERVED = {"yes", "no", "on", "off", "true", "false", "null", "y", "n"}


class Declined(Exception):
    """Only constant messages and tool-generated source locations may go here."""


def refuse(where, reason):
    raise Declined(f"{where}: {reason}")


def load_file(filename, role):
    """Never follow paths obtained from input text; only read explicit arguments."""
    try:
        path = Path(filename)
        if not stat.S_ISREG(path.stat().st_mode):
            refuse(role, "not a regular file")
        with path.open("rb") as stream:
            data = stream.read(LIMIT + 1)
        if len(data) > LIMIT:
            refuse(role, "file exceeds size limit")
        text = data.decode("utf-8")
    except (OSError, UnicodeError, ValueError):
        refuse(role, "cannot read as UTF-8")
    text = text.replace("\r\n", "\n")
    if any(ord(c) < 32 and c != "\n" for c in text) or "\ufeff" in text:
        refuse(role, "control characters, tabs or BOM unsupported")
    return text


@dataclass(frozen=True)
class Atom:
    line: int
    kind: str  # literal, reference
    detail: str  # state for a literal, key name for a reference; never stores actual value
    operator: str = ""
    fallback_state: str = ""  # empty/nonempty only, never the fallback text


def valid_identifier(s, pattern):
    return re.fullmatch(pattern, s) is not None and s.lower() not in RESERVED


def state(value):
    return "nonempty" if value else "empty"


def file_token(s, where):
    # Recognize paired quotes around a literal basename, not YAML escapes.
    quoted = len(s) >= 2 and s[0] in {"'", '"'} and s[-1] == s[0]
    if quoted:
        s = s[1:-1]
    if not re.fullmatch(FILE, s) or s in {".", ".."}:
        refuse(where, "only simple service env filenames supported")
    if quoted:
        return s  # Quoted digits and booleans are strings, not YAML typed nodes.
    # These unquoted spellings can be parsed as non-string YAML nodes.
    # Work only inside the bounded FILE alphabet; this is not a YAML resolver.
    word = s in {"true", "True", "TRUE", "false", "False", "FALSE",
                 "null", "Null", "NULL", ".nan", ".NaN", ".NAN",
                 ".inf", ".Inf", ".INF", "-.inf", "-.Inf", "-.INF", "-"}
    numeric = (s[0] in "-.0123456789" and
               re.fullmatch(r"-?(?:0[xX][0-9a-fA-F]+|0[bB]-?[01]+|0[oO]-?[0-7]+|"
                            r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE]-?[0-9]+)?)",
                            s.replace("_", "")))
    if word or numeric or re.fullmatch(r"[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}", s):
        refuse(where, "ambiguous unquoted service env filename")
    return s


def compose(text):
    """A recognizer, not a general YAML loader; reject everything we don't model."""
    items = [(i, s) for i, s in enumerate(text.split("\n"), 1)
             if s.strip() and not s.lstrip(" ").startswith("#")]
    if len(items) < 3 or items[0][1] != "services:":
        refuse("compose", "expected one services mapping")
    n, line = items[1]
    service = re.fullmatch(r"  (" + NAME + r"):", line)
    if not service or not valid_identifier(service[1], NAME):
        refuse(f"compose:{n}", "unsupported service declaration")
    fields, env, runtime = set(), {}, []
    section = None
    for n, line in items[2:]:
        where = f"compose:{n}"
        m = re.fullmatch(r"    (image|environment|env_file):(.*)", line)
        if m:
            section, arg = m.groups()
            if section in fields:
                refuse(where, "duplicate service field")
            fields.add(section)
            if section == "image":
                if (not re.fullmatch(r" [a-z][a-z0-9]*(?:[-._/][a-z0-9]+)*(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?", arg)
                        or arg[1:].lower() in RESERVED):
                    refuse(where, "unsupported image declaration")
            elif arg:
                if section != "env_file" or not arg.startswith(" "):
                    refuse(where, "unsupported service field syntax")
                runtime.append(file_token(arg[1:], where))
                section = None
            continue
        if section == "env_file" and line.startswith("      - "):
            runtime.append(file_token(line[8:], where))
        elif section == "environment":
            m = re.fullmatch(r"      (" + KEY + r"): (.+)", line)
            if not m or not valid_identifier(m[1], KEY) or m[1] in env:
                refuse(where, "unsupported or duplicate environment entry")
            key, token = m.groups()
            # Restrict quoting deliberately; do not implement escapes or nested templates.
            contents = token[1:-1] if len(token) >= 2 and token[0] == token[-1] == '"' else token
            ref = re.fullmatch(r"\$\{(" + KEY + r")(?:(:-|-)([A-Za-z0-9_.,/@+-]{0,128}))?\}", contents)
            if ref:
                # Compose supplies the effective project name even without an
                # explicit env file. Do not guess it or treat it as missing.
                if ref[1] == "COMPOSE_PROJECT_NAME":
                    refuse(where, "project-name interpolation is outside the simulation")
                # Compose v2.39.4 derives PWD from its working directory.
                if ref[1] == "PWD":
                    refuse(where, "working-directory interpolation is outside the simulation")
                env[key] = Atom(n, "reference", ref[1], ref[2] or "",
                                state(ref[3]) if ref[2] else "")
            elif contents != token and (part := re.fullmatch(
                    r"([A-Za-z0-9 _.,/@:+-]{0,128})\$\{(" + KEY +
                    r")\}([A-Za-z0-9 _.,/@:+-]{0,128})", contents)):
                # The whole string cannot be empty if there is fixed text on
                # either side. Keep only the name, never those literal pieces.
                if not (part[1] or part[3]) or part[2].startswith("COMPOSE_"):
                    refuse(where, "unsupported composed reference")
                if part[2] == "PWD":
                    refuse(where, "working-directory interpolation is outside the simulation")
                env[key] = Atom(n, "composite", part[2])
            elif contents != token and re.fullmatch(LITERAL, contents):
                env[key] = Atom(n, "literal", state(contents))
            else:
                refuse(where, "unsupported scalar or interpolation")
        else:
            refuse(where, "unsupported Compose syntax or extra service")
    if "image" not in fields:
        refuse("compose", "one literal image is required")
    if "env_file" in fields and not runtime:
        refuse("compose", "empty env_file declaration")
    if "environment" in fields and not env:
        refuse("compose", "empty environment declaration")
    if len(set(runtime)) != len(runtime) or len(runtime) > MAX_FILES:
        refuse("compose", "duplicate or excessive service env files")
    return service[1], env, runtime


def definitions(text, role):
    found = {}
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.lstrip(" ").startswith("#"):
            continue
        m = re.fullmatch(r"(" + KEY + r")=([A-Za-z0-9_.,/@:+-]*)", line)
        if not m or m[1] in found:
            refuse(f"{role}:{n}", "unsupported dotenv syntax or duplicate key")
        found[m[1]] = dict(source=role, line=n, state=state(m[2]))
    return found


def trace(service, key, project, runtime_files, inputs, shell):
    if not valid_identifier(service, NAME) or not valid_identifier(key, KEY):
        refuse("arguments", "invalid service name or key")
    name, env, expected = compose(project)
    if name != service:
        refuse("compose", "service not selected by this one-service file")
    if expected != [label for label, _ in runtime_files]:
        refuse("runtime", "supply service env files in declared basename order")
    if len(inputs) > MAX_FILES:
        refuse("inputs", "too many interpolation inputs")
    rows = []
    for i, (_, text) in enumerate(runtime_files, 1):
        entry = definitions(text, f"runtime[{i}]").get(key)
        if entry:
            rows.append(entry)
    sources = [definitions(text, f"input[{i}]") for i, text in enumerate(inputs, 1)]
    if shell is not None:
        sources.append(definitions(shell, "shell-snapshot"))
    if any(k.startswith("COMPOSE_") for source in sources for k in source):
        refuse("inputs", "Compose control variables are outside the simulation")
    expanded = None
    if key in env:
        item = env[key]
        if item.kind in ("reference", "composite"):
            hits = [source[item.detail] for source in sources if item.detail in source]
            winner = hits[-1] if hits else None
            expanded = {"from": winner, "shadowed": list(reversed(hits[:-1])),
                        "status": "resolved" if winner else "missing-input"}
            result = winner["state"] if winner else "empty"
            if item.kind == "composite":
                expanded["literal_text_present"] = True
                result = "nonempty"
            if item.operator:
                use_default = winner is None or (item.operator == ":-" and result == "empty")
                expanded["default_used"] = use_default
                if use_default:
                    result = item.fallback_state
                    expanded["status"] = "defaulted-empty" if winner else "defaulted-missing"
        else:
            result = item.detail
        rows.append(dict(source="compose", line=item.line, state=result, kind=item.kind))
    return {"schema": 1, "scope": "declared-compose-inputs-only", "service": service,
            "key": key, "result": rows[-1]["state"] if rows else "not-declared",
            "winner": rows[-1] if rows else None, "shadowed": list(reversed(rows[:-1])),
            "interpolation": expanded}


def human(report):
    def loc(row):
        return f"{row['source']}:{row['line']} ({row['state']})"
    result = [f"{report['service']}.{report['key']}: {report['result']} (Compose inputs only)"]
    if report["winner"]:
        result.append("Winner: " + loc(report["winner"]))
    for row in report["shadowed"]:
        result.append("Overrides: " + loc(row))
    e = report["interpolation"]
    if e:
        if e.get("literal_text_present"):
            origin = loc(e["from"]) if e["from"] else "missing from supplied inputs; substituted empty"
            result.append("Interpolation segment: " + origin)
            result.append("Fixed text keeps the overall value nonempty; that does not validate the referenced input.")
        elif e.get("default_used"):
            reason = loc(e["from"]) if e["from"] else "missing from supplied inputs"
            result.append(f"Interpolation: {reason}; used the inline fallback (value redacted)")
        else:
            result.append("Interpolation: " + (loc(e["from"]) if e["from"] else
                          "missing from supplied inputs; substituted empty"))
        if e.get("default_used") is False and e["from"]["state"] == "empty":
            result[-1] += "; kept the explicit empty input (fallback applies only if missing)"
        result.extend("Interpolation overrides: " + loc(row) for row in e["shadowed"])
        if not e["from"] and report["shadowed"] and not (e.get("default_used") or e.get("literal_text_present")):
            result.append("If the service env file should win, remove the redundant environment entry.")
    if not report["winner"]:
        result.append("No Compose-level declaration; image defaults and live container are not inspected.")
    return "\n".join(result)


class QuietParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid invocation. Use --help. No argument text is printed.\n")


def main(args=None):
    p = QuietParser(description=__doc__, allow_abbrev=False, prog="compose-env-trace")
    p.add_argument("compose", help="explicit path to a supported one-service Compose file")
    p.add_argument("service")
    p.add_argument("key")
    p.add_argument("--runtime", action="append", default=[], metavar="FILE",
                   help="one service env file, in declaration order; repeat as needed")
    p.add_argument("--input", action="append", default=[], metavar="FILE",
                   help="one explicit interpolation input, lowest precedence first")
    p.add_argument("--shell-snapshot", metavar="FILE", help="optional highest-priority explicit input")
    p.add_argument("--json", action="store_true", help="emit the same value-free trace as JSON")
    opts = p.parse_args(args)
    try:
        if max(len(opts.runtime), len(opts.input)) > MAX_FILES:
            refuse("arguments", "too many files")
        project = load_file(opts.compose, "compose")
        _, _, runtime = compose(project)
        if runtime != [os.path.basename(path) for path in opts.runtime]:
            refuse("runtime", "supply service env files in declared basename order")
        report = trace(opts.service, opts.key, project,
                       [(label, load_file(path, f"runtime[{i}]"))
                        for i, (label, path) in enumerate(zip(runtime, opts.runtime), 1)],
                       [load_file(path, f"input[{i}]") for i, path in enumerate(opts.input, 1)],
                       load_file(opts.shell_snapshot, "shell-snapshot") if opts.shell_snapshot else None)
        print(json.dumps(report, separators=(",", ":")) if opts.json else human(report))
    except Declined as e:
        print(f"Cannot trace: {e}.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
