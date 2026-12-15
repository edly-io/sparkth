# Diagnosis: execute stage failed with setup_failed

## Cause

The run failed before any ticket work began, at the first setup command (`pip install uv`). The sandbox has no
outbound network access: `egress_hosts` is `[]`, and every connection to `pypi.org:443` failed with
`[Errno 13] Permission denied`. That error means the sandbox's egress filter refused the connection. It was not a
DNS failure or an outage on PyPI.

The code and the ticket did not cause this. The other setup commands would fail the same way, because each one
downloads packages:

- `pip install uv` fetches from `pypi.org` (the index) and `files.pythonhosted.org` (the package files).
- `npm install -g bun` fetches from `registry.npmjs.org`.
- `make backend.install` runs `uv sync --frozen`. In `uv.lock`, 202 of the 204 `source =` entries come from
  `https://pypi.org/simple`, so it needs both PyPI hosts. The other two are local or editable packages. If `uv` were
  still missing, the Makefile's `uv` target would try `curl https://astral.sh/uv/install.sh` instead.
- `make frontend.install.dev` runs `bun install --frozen-lockfile`. `frontend/bun.lock` names no custom registry, so
  it uses the default `registry.npmjs.org`.

The SPARKTH-23 decision records (Redis grant cache, bounded Redis calls, marked sessions bypassing the cache, and
one-shot commands awaiting invalidation) cover the feature's design. None of them affects setup, and none needs to
change.

## Fix

Let the sandbox reach the package registries the setup commands use, then rerun the execute stage. The code, spec
and plan need no changes. The hosts needed are:

1. `pypi.org`: the package index for `pip install uv` and `uv sync`.
2. `files.pythonhosted.org`: the wheel and sdist downloads for the same two commands.
3. `registry.npmjs.org`: `npm install -g bun` (including its `@oven/bun-*` platform binary) and `bun install`.

The settings format allows only one change per field, so the block below proposes `pypi.org`, the host in the error.
Whoever applies it must add `files.pythonhosted.org` and `registry.npmjs.org` by hand at the same time. With only
`pypi.org`, the next run will fail one step later, on the package downloads.

Another option is a runner image that already has `uv`, `bun` and warm package caches, which needs less egress. No
built-in image is known to provide this, so this diagnosis does not propose one. Leave `setup_cmds` as they are:
they are plain install commands and are correct.

## Settings changes

```json
[
  {
    "field": "egress_hosts",
    "op": "add",
    "value": "pypi.org",
    "why": "Setup failed because the sandbox refused the connection to pypi.org (Errno 13), and egress_hosts is empty, so pip install uv and uv sync cannot reach the index.",
    "pro": "Lets pip install uv and uv sync --frozen resolve packages, so setup can get past its first step.",
    "con": "Widens sandbox egress. It is not enough alone: files.pythonhosted.org and registry.npmjs.org must also be added by hand, or setup fails on the next download."
  }
]
```
