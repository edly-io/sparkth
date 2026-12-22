# PXC Plugin
The PXC plugin hosts PXC activities and serves them to learners inside the course page of another LMS.
A PXC activity is a portable, sandboxed learning activity e.g a multiple choice question.
For setup and deployment, read the [plugin guide](docs/README.md).

## i. Structure of an Activity
An activity is made of, but not limited to, three files:

| File            | What it is                                                              |
|-----------------|-------------------------------------------------------------------------|
| `manifest.json` | Declares the data, actions and events of the activity.                  |
| `sandbox.js`    | The backend of the activity. It runs on the server inside a sandbox.    |
| `ui.js`         | The frontend of the activity. It runs in the learner's browser.         |

The bundled activities live in `sparkth/plugins/pxc/activities/`.

## ii. Tests
All PXC tests live in `sparkth/plugins/pxc/tests/`.

### a. Sandbox Tests
A sandbox test is a test that compiles or runs a PXC sandbox.

- ALWAYS mark a sandbox test with the `wasm` marker.
- Sandbox tests need the built sample activity, so they skip on a clean checkout.
- Run them with `make test.backend.wasm`. It builds the sample activity first.
- In CI they run in the `pxc-sandbox` job.

### b. Other Tests
Every test without the `wasm` marker runs with the default backend suite: `make test.backend.pytest`.
