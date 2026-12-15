# Diagnosis: execute stage failed with `setup_failed` (second attempt)

## Cause

Setup failed before any ticket work started. The code and the ticket are not at fault.

The earlier blocker is gone: `files.pythonhosted.org` is now allowed and `pip install uv` succeeded
("Requirement already satisfied: uv in /home/agent/venv/...").

The second setup command, `npm install -g bun`, failed with
`EACCES: permission denied, mkdir '/usr/local/lib/node_modules/bun'`. A global npm install writes
into npm's global prefix, `/usr/local`, which is owned by root in the `harness-runner-python:3.13`
image. The runner runs as the unprivileged `agent` user, so the install cannot write there. This
fails on every run, whatever the network allows.

Two blockers from the previous diagnosis are still open and will show up as soon as this one is
fixed:

1. `registry.npmjs.org` is not in `egress_hosts`. Both `npm install bun` (the package and its
   platform binary package `@oven/bun-linux-x64`) and `make frontend.install.dev`
   (`bun install --frozen-lockfile`) download from it.
2. The project needs Python 3.14 (`pyproject.toml:17`, `requires-python = ">=3.14"`), but the image
   has Python 3.13 and no built-in image ships 3.14. `make backend.install` runs `uv sync --frozen`,
   so uv will try to download a managed CPython 3.14 from GitHub, which egress does not allow.

## Fix

No code change is needed. The ticket (grant caching, following the SPARKTH-23 decisions in
`docs/decisions/`) can go ahead once setup succeeds. A person must change the Run settings:

1. Install bun into a prefix the `agent` user owns, instead of `/usr/local`. The pip in use lives in
   `/home/agent/venv`, so `/home/agent/venv/bin` is on `PATH`; installing with
   `npm install --global --prefix /home/agent/venv bun` puts the `bun` binary there, where the
   `make` targets find it. (Assumption: the venv's `bin` is on `PATH` for later setup commands, which
   the successful `pip` call suggests.) Proposed below.
2. Add `registry.npmjs.org` to `egress_hosts`. Proposed below.
3. Give setup Python 3.14: preferably build a runner image with Python 3.14 (and bun preinstalled,
   which would also make step 1 unnecessary). The alternative is allowing uv's managed-Python
   download (`github.com` plus its release-asset host), which widens egress to GitHub. Only one
   image change can be proposed and no built-in image has 3.14, so this is not in the JSON block.

Then run the execute stage again.

## Settings changes

```json
[
  {
    "field": "setup_cmds",
    "op": "set",
    "value": ["pip install uv", "npm install --global --prefix /home/agent/venv bun", "make backend.install", "make frontend.install.dev"],
    "why": "The global npm prefix /usr/local is root-owned, so `npm install -g bun` fails with EACCES; a prefix inside the agent's own venv is writable and its bin dir is already on PATH.",
    "pro": "bun installs without root and lands on PATH, so `make frontend.install.dev` and the bun-based make targets can run.",
    "con": "Puts npm packages inside the Python venv, an unusual location; relies on /home/agent/venv/bin being on PATH for later commands."
  },
  {
    "field": "egress_hosts",
    "op": "add",
    "value": "registry.npmjs.org",
    "why": "Installing bun and the frontend lockfile dependencies downloads every package from the npm registry, which the sandbox currently blocks.",
    "pro": "Lets the bun install and `bun install --frozen-lockfile` fetch the locked frontend dependencies.",
    "con": "Opens one more outbound host. Setup still also needs Python 3.14 (a new image or GitHub egress) before `uv sync` succeeds."
  }
]
```
