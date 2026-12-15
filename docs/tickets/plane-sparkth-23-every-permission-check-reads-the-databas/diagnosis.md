# Diagnosis: execute stage failed with `setup_failed`

## Cause

The run failed during environment setup, before any ticket work started. The code and the ticket were not at fault.

The first setup command, `pip install uv`, could not download the wheel. pip resolved the
package index on `pypi.org`, which is allowed. It then had to fetch the file itself from
`files.pythonhosted.org`, and the sandbox refused that connection (`[Errno 13] Permission denied`).
The Project's `egress_hosts` allows only `pypi.org`. PyPI serves every package file from
`files.pythonhosted.org`, so no pip or uv install can succeed with the current list.

Other blockers would show up later in setup, once this one is fixed:

1. `npm install -g bun` and `make frontend.install.dev` (`bun install --frozen-lockfile`) need the npm
   registry, `registry.npmjs.org`, which is not allowed either. bun's postinstall may also download
   its binary from GitHub.
2. `make backend.install` runs `uv sync --frozen`. The project needs Python 3.14
   (`.python-version` is `3.14`, and `pyproject.toml` and `uv.lock` say `requires-python = ">=3.14"`).
   The runner image is `harness-runner-python:3.13`, and no built-in image ships 3.14. uv will try to
   download a managed CPython 3.14 from GitHub (`github.com` and its release-asset host). Without
   that egress, or an image with 3.14, the backend install fails even when PyPI works.

## Fix

No code change is needed. The ticket (permission grant caching, see the SPARKTH-23 decisions in
`docs/decisions/`) can go ahead unchanged once setup succeeds. A person has to change the Project's
Run settings by hand:

1. Add `files.pythonhosted.org` to `egress_hosts`. This fixes the failure seen in this run (proposed below).
2. Add `registry.npmjs.org` to `egress_hosts` so bun and the frontend dependencies can install.
   Each proposal may change a field only once, so this host is not in the JSON block. Add it in the same edit.
3. Give setup a Python 3.14. Either use a runner image with Python 3.14, which means building a new
   one because none of the built-in images has it, or allow uv's managed-Python download
   (`github.com`, plus the GitHub release-asset host it redirects to).
   Building a 3.14 image is better: it keeps GitHub out of the sandbox egress.

Then run the execute stage again.

## Settings changes

```json
[
  {
    "field": "egress_hosts",
    "op": "add",
    "value": "files.pythonhosted.org",
    "why": "pip and uv download every package file from files.pythonhosted.org, and the blocked connection to it is exactly what made `pip install uv` fail.",
    "pro": "Lets pip install uv and lets `uv sync --frozen` fetch the locked backend dependencies from PyPI's official file host.",
    "con": "Opens one more outbound host. It is PyPI's own CDN, and the install still won't finish without npm registry access and Python 3.14."
  }
]
```
