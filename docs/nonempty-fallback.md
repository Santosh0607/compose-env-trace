# When a Compose setting is nonempty but wrong

A worker expects a concurrency limit of 3, but Compose gives it 10. Both values are nonempty. Instead of looking for an empty variable, find out which definition won.

## Reproduce it with invented values

In a new, empty directory, save the [pinned 0.3.0 Python script](https://raw.githubusercontent.com/Santosh0607/compose-env-trace/9bd8e9ef2b194cb4a8a742649f8688f71428bfc6/compose_env_trace.py) as `compose_env_trace.py`. Python 3.10 or later is sufficient. Check the download before running it:

```sh
python3 -c "import hashlib, pathlib, sys; sys.exit(0 if hashlib.sha256(pathlib.Path('compose_env_trace.py').read_bytes()).hexdigest() == '7dc965ada77f5ac5f9a345dc0bac69897ebd9a10d02f9202b74568ef8f706f71' else 'Checksum mismatch')"
```

Create `limits.env`:

```dotenv
SEMAPHORE_LIMIT=3
```

Create `compose.yaml`:

```yaml
services:
  worker:
    image: busybox
    env_file: limits.env
    environment:
      SEMAPHORE_LIMIT: "${SEMAPHORE_LIMIT:-10}"
```

Also create an empty file named `empty.env`.

Run:

```sh
python3 compose_env_trace.py compose.yaml worker SEMAPHORE_LIMIT --runtime limits.env
```

Expected:

```text
worker.SEMAPHORE_LIMIT: nonempty (Compose inputs only)
Winner: compose:6 (nonempty)
Overrides: runtime[1]:1 (nonempty)
Interpolation: missing from supplied inputs; used the inline fallback (value redacted)
```

The service's `env_file` supplies the container environment, not the inputs for the YAML expression. The expression uses its fallback, and the resulting `environment` entry then overrides the service file. In this example that's 10 instead of 3.

## Choose the intended source

If the YAML expression is intentional, supply the same file as an interpolation input:

```sh
python3 compose_env_trace.py compose.yaml worker SEMAPHORE_LIMIT --runtime limits.env --input limits.env
```

The interpolation line now reads `Interpolation: input[1]:1 (nonempty)`. In this example the value from the file is used. If the service file should be the only source, the other option is to remove the redundant `environment:` mapping (both lines). Keep deliberate overrides.

## Compare with the official renderer

The tracer simulates explicitly supplied inputs and does not render assigned values. Docker's own renderer can show the effective config. With Docker Compose v2 installed, use these POSIX shell commands on the **invented files only**:

```sh
env -u SEMAPHORE_LIMIT docker compose --env-file empty.env -f compose.yaml config
env -u SEMAPHORE_LIMIT docker compose --env-file limits.env -f compose.yaml config
```

Run both commands before removing the mapping. The first explicitly supplies no interpolation value; the second supplies one. The rendered concurrency settings are 10 and 3 respectively. The commands don't start a container. For a trusted standalone Compose v2 executable, substitute `docker-compose` for `docker compose`.

Docker's rendered config can contain assigned values, including secrets in real projects. Do not share a real config dump. The tracer omits assigned text but still reports selected service/variable names, source roles, line numbers and empty/nonempty state. It does not discover files or host environment; pass the intended inputs explicitly. This small fixture explains the precedence rule, not any live worker or arbitrary YAML project. Multiple services, directory-qualified service env paths (such as `./limits.env`), long-form `env_file` syntax, and list-form environments exceed the tracer's supported subset; use the official renderer for those.

Further reading: Docker's [interpolation inputs](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/), [service env files](https://docs.docker.com/reference/compose-file/services/#env_file) and [runtime precedence](https://docs.docker.com/compose/how-tos/environment-variables/envvars-precedence/). The script is MIT-licensed; include its [license and copyright notice](https://raw.githubusercontent.com/Santosh0607/compose-env-trace/9bd8e9ef2b194cb4a8a742649f8688f71428bfc6/LICENSE) if redistributing it.
