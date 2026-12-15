# Diagnosis: spec stage failed with `setup_failed` (fourth attempt)

## Cause

Setup failed before any ticket work started. The code, the ticket and the SPARKTH-23 decisions in
`docs/decisions/` are not at fault.

The setup command proposed by the previous diagnosis is now in the Run settings:
`npm install --global --prefix /home/agent/venv bun @oven/bun-linux-x64`. `pip install uv` still
succeeds. This time npm did not fail on a missing optional package or on bun's postinstall
script. It failed while fetching the package metadata:

```
npm error code ECONNRESET
npm error network request to https://registry.npmjs.org/@oven%2fbun-linux-x64 failed, reason: socket hang up
```

`registry.npmjs.org` is already an allowed egress host, and npm reached it for the `bun` package
in the earlier runs. A `socket hang up` means the connection was opened and then dropped by the
registry or by the sandbox proxy before a reply arrived. That is a network fault, not a wrong
command, a missing permission or a blocked host. Nothing in the log points to a lasting cause, so
the most likely reading is a transient failure.

Assumption, not checked: the proxy does not reset requests to this one URL every time. If the same
error comes back on a rerun, the proxy may be dropping the `@oven` scoped request (the `%2f`
encoded scope) or timing out on it, and the person who runs the sandbox should check the proxy logs.

One blocker from the earlier diagnoses is still open and will show up as soon as npm succeeds. The
project needs Python 3.14 (`pyproject.toml:17`, `requires-python = ">=3.14"`). The image
`harness-runner-python:3.13` has 3.13, and no built-in image ships 3.14. `make backend.install` runs
`uv sync --frozen`, so uv will try to download a managed CPython 3.14 from GitHub, which egress does
not allow.

## Fix

No code change is needed.

1. Run the stage again. The npm command and its egress host are correct, so a rerun should get past
   the dropped connection. npm already retries fetches a few times on its own, so a persistent
   failure points to the sandbox proxy, not to the settings.
2. Before or with the rerun, a person must give setup Python 3.14. The better option is a runner
   image with Python 3.14 that also has bun preinstalled, which removes the npm step and this
   network fault with it. The other option is to allow uv's managed-Python download, which needs
   `github.com` and its release-asset host in egress and so widens access to GitHub. No built-in
   image has Python 3.14, so no one-click settings change is proposed here.
