# Give your Google Antigravity team more models and GPUs

Keep Gemini in charge in the CLI, IDE, or Desktop App and delegate specific questions to specialist agents. Antigravity Bridge lets you compare multi-provider reviews, assemble native `/swarm` teams, and use local or cloud GPUs with explicit privacy and spend controls.

[Supported Model Suppliers](docs/guides/model-suppliers.md) — Compare accounts, costs and privacy.

**Before you start** — Install Google Antigravity and Python 3.10+. The preview needs no API key or local server.

## Install & Check

```bash
pip install agy-bridge
```

This installs the bridge in your active Python environment.

```bash
agy-bridge doctor
```

Check that the report finds Antigravity. Once installed, ask Antigravity to configure any [supported model supplier](docs/guides/model-suppliers.md) (“Set up Codex CLI so that it works with Antigravity Bridge”) and it will guide you through sign-in or key setup.

Preview a local coding model before downloading weights or changing your setup.

<!-- acceptance: readme-local-preview -->
```bash
agy-bridge connect ollama --model qwen2.5-coder:7b --dry-run --json
```

Look for `"default_model": "qwen2.5-coder:7b"` and `"upstream_url"` in the JSON launch plan. The preview stops before opening a session.

Follow the **[3-Minute Quick Start](docs/QUICKSTART.md)** to launch it. In the new Antigravity chat, ask “Reply with LOCAL READY.” Check for that reply and a request in the Ollama log.

**Undo / Reset** — Exit the launched session. The preview needs no cleanup.

## What You Can Unlock (6 Core Workflows)

| When you want to… | Start here |
|---|---|
| Try another provider alongside your usual IDE | [Connect a model](docs/workflows/connect-a-model.md) |
| Ask a second model about a tricky algorithm | [Add a specialist](docs/workflows/add-a-specialist.md) |
| Catch a regression before committing | [Review code](docs/workflows/review-code.md) |
| Split an investigation across independent workers | [Build a swarm](docs/workflows/build-a-swarm.md) |
| Check whether an open model fits your hardware | [Use a GPU](docs/workflows/use-a-gpu.md) |
| Inspect destinations and limit a session’s cost | [Control data and spend](docs/workflows/control-data-and-spend.md) |

![Antigravity Bridge Assistant in Antigravity Desktop App](docs/assets/assistant/app-team.png)

*Optional side-pane Assistant (`agy-bridge ui setup`) for choosing reviewers and checking recorded usage inside Antigravity.*

## Documentation

| Resource | What you'll find |
|---|---|
| [Quick Start](docs/QUICKSTART.md) | Two paths to a first reply |
| [Workflows](docs/workflows/README.md) | A decision guide and focused tutorials |
| [Videos](docs/videos/README.md) | Recorded walkthroughs by task |
| [Capability matrix](docs/reference/capability-matrix.md) | Commands, profiles and tools |
| [Security](SECURITY.md) and [architecture](docs/internals/architecture.md) | Trust boundaries and implementation details |

Antigravity Bridge is an unofficial MIT-licensed community project. You are responsible for following upstream providers’ terms of service and reviewing [SECURITY.md](SECURITY.md) for attestation limits and non-TEE data boundaries.
