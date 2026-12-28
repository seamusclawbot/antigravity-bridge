# Contributing to `antigravity-bridge`

Thank you for your interest in contributing! Before opening a pull request, please review [`ArchitectureGuide.md`](ArchitectureGuide.md) (especially the engineering invariants), [`SECURITY.md`](SECURITY.md), and [`docs/USE_CASE_MATRIX.md`](docs/USE_CASE_MATRIX.md).

## Core Principles

1. **Zero third-party runtime dependencies for the core CLI:** `src/agy_bridge/` and the compatibility shims (`nearai_agy.py`, `attestation_evidence.py`, `colab_hf.py`, `grok_peer.py`) must run on Python 3.10+ standard library only. Cryptographic verifier dependencies belong strictly under `[project.optional-dependencies].verifiers` and `requirements-verifier.txt`.
2. **Fail-closed security posture:** Never weaken attestation checks, URL/redirect validation, header/payload bounds, or secret redaction. Never claim independent TEE verification without authoritative verifier semantics.
3. **Offline-first unit tests:** All unit tests in `tests/` must run completely offline without making live network calls or requiring a `NEAR_AI_KEY`.
4. **Living Use-Case Matrix governance:** Every PR that adds or changes a top-level CLI command, nested subcommand, `connect` preset, profile, generated plugin/skill, or MCP tool must update [`docs/USE_CASE_MATRIX.md`](docs/USE_CASE_MATRIX.md) (and the relevant [`docs/use-cases/*.md`](docs/use-cases/) playbook) to either **add a new Use Case**, **expand an existing Use Case / sub-flow**, or **classify the surface as Core Setup/Health or Legacy/Compat**. This invariant is enforced in CI by `tests/test_use_case_matrix_coverage.py`.

## Local Development Setup

```bash
git clone https://github.com/seamusclawbot/antigravity-bridge.git
cd antigravity-bridge

# Core stdlib-only tests (no optional verifier deps required)
python3 -m venv .venv
.venv/bin/pip install pytest
.venv/bin/pytest -v --ignore=tests/test_cryptographic_verifiers.py

# Full test suite including cryptographic TDX / NRAS / OHTTP / signature verifiers
.venv/bin/pip install -e ".[verifiers,dev]"
.venv/bin/pytest -v
```

## Pre-PR Verification Checklist

Run the same checks enforced in CI before submitting:

```bash
python3 -m py_compile nearai_agy.py attestation_evidence.py verifiers/*.py
for f in bin/nearai-* examples/*.sh; do bash -n "$f"; done
.venv/bin/pytest -v
./nearai_agy.py doctor
./nearai_agy.py pro setup --dry-run
```

## Secret & Privacy Hygiene

- **Never** commit API keys, JWTs, private keys, raw live attestation responses, or personal `/Users/<name>` / `/home/<name>` paths.
- `tests/test_secret_hygiene.py` runs automatically in CI to catch accidental credential or personal-path leaks.
- For security vulnerabilities, **do not open a public issue** — follow the private reporting instructions in [`SECURITY.md`](SECURITY.md).

## Verify the Assistant

Use Node 22 and the project Python environment. From the repository root run

```sh
cd ui && npm ci
npm run typecheck && npm run build
npx playwright install chromium
export CHROME_EXECUTABLE_PATH=playwright
npm run test:e2e
npm run test:e2e -- --require-browser
npm run screenshots -- --require-browser
cd ..
git diff --exit-code -- src/agy_bridge/resources/assistant.html
```

Normal E2E skips when Chromium is missing. Strict E2E fails and is required for release verification. Inspect the six sanitized fixture captures in `docs/assets/assistant/`. Include intentional tracked HTML changes with frontend edits and repeat the build on a clean checkout to check drift.

Follow the [CI dist-test job](.github/workflows/ci.yml) to install the wheel in a fresh environment outside the checkout. With disposable configuration, check the installed logo and read `ui://agy-bridge/assistant.html` over stdio with UI enabled. Confirm the MIME type and packaged content.

Repeat the [live acceptance checks](docs/plans/LIGHTWEIGHT_GUI_MCP_APP_ACCEPTANCE_TESTS.md) in both Desktop App and IDE. Record versions, plugin lifecycle, pane rendering, stale attachment recovery and manual probe behavior separately from mocked browser results.

## Documentation changes

Run `pytest tests/docs/ -v` before submitting reader-facing changes. The
[documentation acceptance guide](docs/maintainers/documentation-acceptance.md)
covers executable examples, clean-room scenarios and optional editorial reviews.
