# Diagnosis: spec stage failed with `setup_failed` (third attempt)

## Cause

Setup failed before any ticket work started. The code, the ticket and the SPARKTH-23 decisions in
`docs/decisions/` are not at fault.

The fixes from the previous diagnosis took effect. `pip install uv` succeeds. The npm install now
writes to `/home/agent/venv/lib/node_modules/bun`, so the `EACCES` error on `/usr/local` is gone.
`registry.npmjs.org` is now an allowed egress host.

The second setup command,
`npm install --global --prefix /home/agent/venv --include=optional bun`, now fails in the bun
package's `postinstall` script (`node install.js`):

```
Failed to find package "@oven/bun-linux-x64". You may have used the "--no-optional" flag ...
Error: Failed to install package "bun"  at .../bun/install.js:427
```

The `bun` npm package ships only a placeholder binary. Its postinstall script copies the real
binary from the platform package `@oven/bun-linux-x64`, which `bun` declares as an
`optionalDependency`. npm did not place that optional package in the tree, even with
`--include=optional`. Global installs are known to drop optional dependencies sometimes.
The script then tries its own fallbacks: a nested `npm install`, and a direct tarball download
from the registry that uses Node's own HTTP client. The direct download ignores the npm proxy
settings. Both fallbacks failed in the sandbox.

Assumption, not checked: the runner CPU supports AVX2. The script asked for `bun-linux-x64`,
not the `-baseline` build, which suggests it does.

One blocker from the earlier diagnoses is still open. It will show up as soon as bun installs:
the project needs Python 3.14 (`pyproject.toml:17`, `requires-python = ">=3.14"`). The image
`harness-runner-python:3.13` has 3.13, and no built-in image ships 3.14. `make backend.install`
runs `uv sync --frozen`, so uv will try to download a managed CPython 3.14 from GitHub. Egress
does not allow GitHub, so that download will fail.

## Fix

No code change is needed. A person must change the Run settings:

1. Name the platform package in the same npm command as bun:
   `npm install --global --prefix /home/agent/venv bun @oven/bun-linux-x64`.
   npm then installs it as a direct dependency, not an optional one, at
   `/home/agent/venv/lib/node_modules/@oven/bun-linux-x64`. bun's postinstall finds it through
   Node's normal lookup in parent folders, copies the binary, and never reaches the network
   fallbacks. If the runner turns out to lack AVX2, use `@oven/bun-linux-x64-baseline` instead.
   This change is proposed below.
2. Give setup Python 3.14. The better option is a runner image with Python 3.14 that also has bun
   preinstalled, which makes step 1 unnecessary. The other option is to allow uv's managed-Python
   download, which needs `github.com` and its release-asset host in egress and so widens access
   to GitHub. No built-in image has Python 3.14, so this change is not in the JSON block.

Then run the stage again.

## Settings changes

```json
[
  {
    "field": "setup_cmds",
    "op": "set",
    "value": ["pip install uv", "npm install --global --prefix /home/agent/venv bun @oven/bun-linux-x64", "make backend.install", "make frontend.install.dev"],
    "why": "bun's postinstall fails because npm left out its optional platform package @oven/bun-linux-x64; naming it in the command installs it as a direct dependency, so the postinstall finds the binary locally.",
    "pro": "bun installs offline-safe from packages npm already fetched through the allowed registry, with no network fallback in install.js.",
    "con": "Hard-codes the linux-x64 (AVX2) build; a non-AVX2 or arm64 runner would need a different package. Setup still also needs Python 3.14 before uv sync succeeds."
  }
]
```
