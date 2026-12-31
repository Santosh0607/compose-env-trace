# Compose Env Trace

A variable can end up empty in Compose even when a service env file defines it. Compose Env Trace shows which supplied definition wins for one variable in one service, which definitions it overrides, and whether the result is empty. It reports variable names and source lines, not assigned values. It works offline without Docker, a Docker socket, or third-party dependencies. It does not discover environment files or change your project.

Version 0.3.0 also handles a single embedded variable, such as a password in a connection string. The whole string can be nonempty even if the password is missing or blank. The example below shows how to tell those cases apart without printing the string. The downloads are pinned to the same 0.3.0 source, not a PyPI release.

## Try a connection string

With Python 3.10 or later, [download the pinned 0.3.0 source ZIP](https://github.com/Santosh0607/compose-env-trace/archive/9bd8e9ef2b194cb4a8a742649f8688f71428bfc6.zip), extract it, and open a terminal in the extracted folder containing `compose_env_trace.py`. No Git, GitHub account, pip install, or Docker daemon is needed. Run:

```sh
python3 compose_env_trace.py examples/connection.yaml web DATABASE_URL
python3 compose_env_trace.py examples/connection.yaml web DATABASE_URL --input examples/blank-password.env --json
```

The example contains `DATABASE_URL: "postgresql://demo:${DATABASE_PASSWORD}@db/app"`. The first call reports a missing interpolation segment; the second reports `input[1]:2` with state `empty`. Both report the overall setting as `nonempty` because of the fixed text. This does **not** validate a password, a URL, a database connection, or credentials. Neither segment text nor the referenced variable name is printed. JSON adds `winner.kind: "composite"` and `interpolation.literal_text_present: true` for this supported case; `interpolation.status` and `interpolation.from` still describe the segment, not the whole string.

## Try one file without Git, pip or a GitHub account

With Python 3.10 or later, save [`compose_env_trace.py` (0.3.0)](https://raw.githubusercontent.com/Santosh0607/compose-env-trace/9bd8e9ef2b194cb4a8a742649f8688f71428bfc6/compose_env_trace.py) in a new folder. If your browser displays the source, use **Save As** and keep the `.py` extension. If you redistribute it, include the [MIT license and copyright notice](https://raw.githubusercontent.com/Santosh0607/compose-env-trace/9bd8e9ef2b194cb4a8a742649f8688f71428bfc6/LICENSE).

In that folder, verify the file **before** running it. This check exits with `Checksum mismatch` if the bytes differ:

```sh
python3 -c "import hashlib, pathlib, sys; h = hashlib.sha256(pathlib.Path('compose_env_trace.py').read_bytes()).hexdigest(); sys.exit(0 if h == '7dc965ada77f5ac5f9a345dc0bac69897ebd9a10d02f9202b74568ef8f706f71' else 'Checksum mismatch')"
```

If it succeeds, run `python3 compose_env_trace.py --help`. To see what the default operators do, create these two small files in your new folder:

```yaml
# compose.yaml
services:
  web:
    image: busybox
    environment:
      IF_MISSING: "${MODE-blue}"
      IF_BLANK: "${MODE:-blue}"
```

```text
# blank.env
MODE=
```

```sh
python3 compose_env_trace.py compose.yaml web IF_MISSING --input blank.env
python3 compose_env_trace.py compose.yaml web IF_BLANK --input blank.env
```

The first result is **empty** because `MODE` is present. The second is **nonempty** because `:-` also uses the fallback for an empty input. Neither command prints the assigned text. No Docker engine or package installation is needed.

## Run from this repository

Use Python 3.10 or later. No Docker daemon, package index, or installation is needed:

```sh
git clone https://github.com/Santosh0607/compose-env-trace.git
cd compose-env-trace
python3 compose_env_trace.py examples/compose.yaml web MODE --runtime examples/base.env --runtime examples/dev.env
```

To install the console command from that checkout, activate a virtual environment and run `python -m pip install .`, then `compose-env-trace --help`.

### Install from a pinned public Git commit

Alternatively, with Python 3.10 or later, Git, and an active virtual environment, install the exact 0.3.0 source commit without cloning manually or signing in to GitHub:

```sh
python -m pip install "compose-env-trace @ git+https://github.com/Santosh0607/compose-env-trace.git@9bd8e9ef2b194cb4a8a742649f8688f71428bfc6"
compose-env-trace --help
```

Both installation methods may need network access to fetch build-time dependencies such as setuptools; the pinned Git install also downloads source from GitHub. The installed CLI itself works offline and has no runtime dependencies. These are **source installations**, not a claim of a PyPI release. Do not substitute an unverified package from an index. Never send real environment files in issue reports.

After a successful main-branch build, the [checks workflow](https://github.com/Santosh0607/compose-env-trace/actions/workflows/checks.yml) is configured to keep the tested wheel, source archive and checksums under **Artifacts → compose-env-trace-distributions** for seven days. Downloading a workflow artifact requires GitHub sign-in. If that artifact has expired or no successful build is available, use the source checkout instead. This does not publish to PyPI.

## Changes in 0.1.5

An unquoted `env_file: true` or `env_file: 123` is not a filename in Docker Compose, even if a file with that name exists. Version 0.1.5 declines these tokens in both scalar and list form, instead of reporting a value from a file Compose would not use. Numeric- or date-shaped tokens are conservatively outside this tool's subset, even when a parser could treat an out-of-range value as text. In the pinned 0.3.0 download, use an unambiguous bare name like `123.env` or `true.env`.

## Changes in 0.1.4

When an environment value refers to `${COMPOSE_PROJECT_NAME}`, the CLI exits with status 2 instead of reporting an empty value. Compose can supply that name from the project directory or its own options; this offline tool does not guess it. Literal assignments to a container variable named `COMPOSE_PROJECT_NAME` still work. No input format or runtime dependency changed.

## Why the env file loses

Expected output:

```text
web.MODE: empty (Compose inputs only)
Winner: compose:8 (empty)
Overrides: runtime[2]:1 (nonempty)
Overrides: runtime[1]:1 (nonempty)
Interpolation: missing from supplied inputs; substituted empty
If the service env file should win, remove the redundant environment entry.
```

Both files define MODE. The winning YAML entry says to look up MODE *during Compose interpolation*. Service env files are not interpolation inputs. With no explicit interpolation source in this simulation, the YAML entry substitutes an empty string and overrides both runtime file definitions.

A fallback can hide a similar problem even when the result is nonempty: [Diagnose a wrong concurrency setting](docs/nonempty-fallback.md).

1. Append `--input examples/interpolation.env` to try a **defined but empty** interpolation input. The result is still empty, but you now see its origin.
2. Append `--shell-snapshot examples/shell.txt` as well. The simulated shell entry wins, and the now-overridden interpolation source is reported.
3. Replace `MODE` in the command with `COLOR`: there is no YAML override, so the most recent runtime file wins. Use `NOT_DECLARED` instead to see that the Compose file did not set the variable. That does **not** rule out a default in the image.
4. Add `--json` for machine-readable output. Input-role numbers are one-based, matching argument order. `compose` is the explicit YAML file.

## Which files to pass

- `--runtime FILE`: pass each service env file in the order declared in the Compose file. The basename must match the entry, but you supply the actual path. The tool never opens paths found in the YAML.
- `--input FILE`: repeat this flag to simulate explicitly supplied interpolation env files in order.
- `--shell-snapshot FILE`: pass a shell environment snapshot in the same simple format. This has the highest priority.

The tool does not infer these inputs from the working directory, host environment, a running container, or Compose defaults. A real shell variable will **not** take effect here unless you include it in the snapshot. When sharing reproductions, use invented values with the same empty/nonempty state.

Exit 0 = supported case explained (including missing). Exit 2 = malformed invocation, unreadable input, or unsupported syntax; no speculative answer. An override is not necessarily a bug. Do not remove deliberate overrides.

## Supported syntax and limits

- One UTF-8 Compose file, one service, at the exact indentation shown. Only `services`, an uncomplicated literal `image` name/tag, optional `env_file` (one simple basename or a list of them), and optional mapping-form `environment`. In this checkout, a basename may also be wrapped in matching single or double quotes, as in Docker’s [service env file example](https://docs.docker.com/compose/how-tos/environment-variables/set-environment-variables/#use-the-env_file-attribute). `env_file: "webapp.env"` still needs `--runtime webapp.env`. Quote marks are not part of the name, so `base.env` and `"base.env"` are duplicates. Only the existing basename alphabet is accepted inside quotes: no directory components, spaces, escape sequences, or variable references. The pinned 0.3.0 downloads above do not include this extension. All files must still be supplied explicitly in declaration order.
- Environment values can be a single simple double-quoted literal, or a single `${KEY}`, `${KEY-word}` or `${KEY:-word}` expression, optionally double-quoted. The last two accept only a literal `word`: 0–128 ASCII letters, digits or `_.,/@+-`. No quoting, whitespace, nesting or interpolation is allowed inside that word. `-` uses the fallback only if the input is absent; `:-` also uses it if a supplied input is explicitly empty. Empty literal is `""`. Variable names follow the usual ASCII identifier syntax. Quoted literals permit letters, digits, spaces and `_.,/@:+-`; no escapes. A double-quoted scalar may also contain one simple `${KEY}` surrounded by fixed text: at least one side must be nonempty, and each side is limited to 128 characters from the quoted-literal alphabet. Unquoted composites, fallback operators inside composites, multiple references and `COMPOSE_*` references in composites are outside the subset. Ambiguous YAML identifiers are rejected. A reference to `COMPOSE_PROJECT_NAME` is declined with or without a literal fallback anywhere in the file: Compose [supplies the project name itself](https://docs.docker.com/reference/compose-file/version-and-name/#name-top-level-element), but this tracer does not infer names from paths or CLI options. A reference to `PWD` is also declined, whether used alone, with a fallback, or in a composed value, even if explicitly supplied. The [tested Compose v2.39.4 CLI sets `PWD` from its working directory](https://github.com/docker/compose/blob/v2.39.4/cmd/compose/compose.go); the tracer does not infer that directory. Literal service variables named `COMPOSE_PROJECT_NAME` or `PWD` remain ordinary container settings.
- Input and runtime env files contain `KEY=value`, one per line, with blank lines and whole-line comments permitted. Values may be empty or consist of letters, digits, and `_.,/@:+-`. Spaces, inline comments, quotes, variable expansion, duplicates, exports, and valueless assignments are unsupported. UTF-8 LF/CRLF; limits of 128 KiB per file and 16 files per role group. No Compose control variables in the interpolation inputs.
- **Not** a YAML validator, dotenv implementation, secrets manager, or live Compose emulator. Multi-service files, overrides/includes/extends, YAML anchors, profiles, image/build/entrypoint defaults, `run -e`, CLI self-configuration, bare environment keys, and advanced interpolation are out of scope. Unsupported syntax in any supplied file fails the whole trace.
- Output deliberately omits raw lines, assignment strings and full file paths (including on errors). It does show the identifiers you explicitly request and whether values are empty. The provided files are read into local memory; this is not a zero-knowledge tool. Only pass files you intend to read.

## Blank versus missing: a two-line example

With the optional shell snapshot `MODE=` and a lower-precedence interpolation input `MODE=dev`, `COLOR: "${MODE-blue}"` stays empty. Change only the expression to `COLOR: "${MODE:-blue}"` and the literal fallback supplies a nonempty value. The tracer reports the empty shell assignment and overridden input line but neither assigned value nor the fallback text. An empty fallback (`${MODE:-}`) reports an empty result and still records that the fallback was selected. For these two operators only, JSON adds `interpolation.default_used`; `status` is `defaulted-empty` or `defaulted-missing` when a fallback was selected, otherwise `resolved`. The source in `interpolation.from` is the selected interpolation *input* (if present), not the location of the fallback; the expression location is `winner`.

## Verify

```sh
python3 -B -m unittest -v
```

The included suite checks source ordering, missing versus empty, correct unsupported-case behavior, and secret-marker non-disclosure on both successful output and failures, including JSON and command-line errors. The CLI is invoked against only synthetic fixtures. See `TEST-RESULTS.txt` for the original v0.1.0 historical record. See `PARITY-RESULTS.txt` for dated coverage, including the v0.2.0 default-expression checks and the earlier v0.1.1 historical record.

### Synthetic Compose parity (v0.1.1)

Run `python3 -B parity.py` if Docker Compose v2 is installed system-wide. Alternatively, run `python3 -B parity.py --standalone /absolute/path/to/docker-compose` with a trusted standalone v2 executable. A running Docker Engine is neither needed nor contacted; the harness supplies a nonexistent socket. A plugin installed only in the user's home may not be discovered because the harness deliberately isolates HOME and DOCKER_CONFIG. Exit 0 = all cases passed; 1 = a case failed; 77 = renderer unavailable, **not** a pass. This harness is for POSIX environments.

The command generates its own twelve fictional fixtures (there is no option for a user configuration). It calls only Compose's version and local config renderer. Each case compares the exact effective fictional string, including missing vs explicitly empty, to manually specified expectations using distinct markers. The source tool still emits only empty/nonempty state, role, and line; the harness separately checks that claimed winner, line, and overridden sources match the known fixture layout. **Docker does not certify those source lines**; its independent observable is the effective configuration. Compose output is captured, not logged. No images are pulled or built, no containers are launched, and no real env file is opened.

`PARITY-RESULTS.txt` records a private run against the [official Compose v2.39.4 binary](https://github.com/docker/compose/releases/tag/v2.39.4), alongside negative controls proving that same-class but wrong effective values and incorrect line assignments fail the comparator. A single version and twelve supported cases do not establish full YAML support, behavior inside a container, image defaults, or agreement with every Compose release.

References: Docker's [effective config](https://docs.docker.com/reference/cli/docker/compose/config/), [interpolation inputs](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/), [runtime precedence](https://docs.docker.com/compose/how-tos/environment-variables/envvars-precedence/), and [ordered service env files](https://docs.docker.com/reference/compose-file/services/#env_file).

To compare literal default expressions and YAML-looking fallback text through the official renderer, run `python3 -B parity_defaults.py` or supply `--standalone /path/to/docker-compose`. It creates only fabricated inputs and does not start containers; failure to find a renderer exits 77, not a pass.

For the quoted single-segment connection-string extension use `python3 -B parity_composites.py --standalone /path/to/docker-compose`. It generates fictional inputs only, compares the renderer’s effective text to synthetic expectations, and checks the tracer’s separate per-source metadata. Raw values are never logged. This is not a general redactor for `docker compose config` output.

## Context and design

The idea came from [this Docker user report](https://www.reddit.com/r/docker/comments/1rtlkp7/how_to_properly_use_the_env_file_directive/) and the Docker docs on [interpolation](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/), [precedence](https://docs.docker.com/compose/how-tos/environment-variables/envvars-precedence/), and [config](https://docs.docker.com/reference/cli/docker/compose/config/). The tool keeps track of each source and its empty/nonempty state in two separate stages: Compose interpolation and runtime overrides.

The parser, synthetic examples, and tests are an original, AI-assisted implementation, not a copy of Compose's code. The Compose specification, project names, linked report and external tool belong to their respective projects. No Docker binaries or third-party source are bundled. This is independent software, not a Docker product.


## Development and licensing

Python 3.10+ is required. Run the examples from the source tree. To exercise package creation and install, run `mkdir dist-check`, then `python verify_install.py dist-check` in a Python environment with setuptools 77.0.3+ and venv/pip available. See [CONTRIBUTING.md](CONTRIBUTING.md) and [LICENSE](LICENSE). Only synthetic examples are suitable for bug reports.
