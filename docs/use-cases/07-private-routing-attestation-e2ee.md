# Private & Uncensored TEE Audits, Attestation & E2EE · UC07

## Developer Problem & Why It Matters

Before sending a patch for review, check which models can receive it, what evidence the gateway returns and how the request travels. If your project requires proof of enclave execution, stop before sharing the patch.

## [Assistant v1.1](14-lightweight-side-pane-ui.md) · Check evidence before sharing a patch

> Does this team qualify for TEE routing, and what can I verify before sending code?

**Team** and **Checks** show TEE eligibility. Explicitly run `ui_attestation_check` to fetch network evidence for the gateway/default preflight. Optional `verify_crypto` checks the evidence cryptographically. Treat failed or unavailable checks as unresolved.

Even a valid gateway quote cannot verify every selected model individually or prove execution of a specific request. Expect `overall: unverified` until upstream verification contracts exist. The `private` profile still fails closed by default.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Find TEE models with tool support and show me the abliterated options. | Filters the catalog by provider classification, capability and name. |
| Check this route and explain why my private session won’t start. | Checks route evidence and enforces the profile’s launch policy. |
| Collect gateway and model evidence, then check the signature on a short reply. | Correlates request evidence and checks the signed chat exchange. |
| Test encrypted inference with v4 and show me how to select v3. | Exercises encrypted inference through the proxy. |
| Ask one TEE specialist about retries, then restrict my staged review to TEE models. | Filters dynamic selection and checks every panel member. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC07.1 · TEE and abliterated model selection

**What the user actually prompts (1–2 lines)**

> Find TEE models with tool support and show me the abliterated options.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Start with the full shortlist. The second command narrows it to abliterated releases for authorized audits where a model refuses a legitimate request. That label describes model behavior. Check the route separately, even for open weights.

```sh
agy-bridge list --tee-only --tools-only
agy-bridge list --tee-only --tools-only --search abliterated
```

### UC07.2 · Private launch preflight

**What the user actually prompts (1–2 lines)**

> Check this route and explain why my private session won’t start.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Check one model first. `run private` performs its own preflight and refuses to launch with unverified evidence. Use the last command only if your policy permits that uncertainty and the input is safe to share.

```sh
agy-bridge attest-route-check Qwen/Qwen3.8-27B
agy-bridge run private
agy-bridge run private --allow-unverified
```

### UC07.3 · Evidence and cryptographic checks

**What the user actually prompts (1–2 lines)**

> Collect gateway and model evidence, then check the signature on a short reply.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Use `verify` for a quick report. `attest-evidence` (alias `attestation-evidence`) requests fresh evidence with a nonce and checks TLS fingerprint binding where available. `--verify-crypto` adds checks for available Intel TDX quotes and NVIDIA GPU evidence. Leave `--allow-out-of-date-tcb` off to avoid accepting an outdated trusted computing base.

`verify-chat` sends a live completion and retrieves its signature by chat ID. A valid signature links the exchange to a signer. Check the separate hardware evidence before drawing conclusions about where it ran.

When you hold caller-trusted reference values, add `--pin-mr-td`, `--pin-mr-config-id`, or `--pin-rt-mr3` (gateway), `--pin-model-mr-td`/`--pin-model-mr-config-id`/`--pin-model-rt-mr3` (model), and repeatable `--ita-policy-id` (with `--ita-jwks-url`) alongside `--verify-crypto` (requires optional `[verifiers]` extra). Even when individual quotes or ITA tokens verify against pinned policies, NEAR AI `overall` remains `unverified` pending an upstream chained model-to-Gateway proof.

For standalone tokens, use `agy-bridge attest gcp-cs` (GCP Confidential Space H100 OIDC/EAT JWT — verifies workload identity via pinned `image_digest` plus CPU/GPU TEE state, **not** per-invocation inference receipts unless the workload signs request/response hashes) or `agy-bridge attest ita` (caller-pinned Intel Trust Authority JWT).

```sh
agy-bridge verify Qwen/Qwen3.8-27B
agy-bridge attest-evidence Qwen/Qwen3.8-27B --verify-crypto --json
agy-bridge attest-evidence Qwen/Qwen3.8-27B --verify-crypto --pin-mr-td <96-hex> --ita-policy-id <uuid> --json
agy-bridge verify-chat Qwen/Qwen3.8-27B --prompt 'Reply with OK.' --json
agy-bridge attest gcp-cs --token-file token.jwt --audience https://svc.example --nonce <nonce> --image-digest sha256:<64-hex> --json
agy-bridge attest ita --token-file ita.jwt --policy-id <uuid> --pin-mr-td <96-hex> --json
```

### UC07.4 · Opt-in E2EE v3 and v4

**What the user actually prompts (1–2 lines)**

> Test encrypted inference with v4 and show me how to select v3.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Start with the smoke test. Choose the protocol your route supports. The second example starts a v3 session with the explicit preflight exception. Keep the proxy enabled because `--direct` bypasses it.

```sh
agy-bridge smoke-test --models Qwen/Qwen3.8-27B --e2ee --e2ee-version 4
agy-bridge run private --allow-unverified --e2ee --e2ee-version 3
```

### UC07.5 · Specialist and council policy

**What the user actually prompts (1–2 lines)**

> Ask one TEE specialist about retries, then restrict my staged review to TEE models.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Use `--tee` with dynamic selection. An explicit `--model` overrides budget selection. For a panel, `--tee-only` rejects ineligible reviewers. The encryption option on the first request does not carry over to the [diff review](03-multi-model-council.md).

```sh
agy-bridge pro exec --budget balanced --tee --e2ee --prompt 'When can retrying a write duplicate it?'
agy-bridge diff-review --staged --preset tee-security --tee-only
```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md). Confirm the example ID in the live catalog. Install the `verifiers` extra for cryptographic checks and `e2ee` for encryption. Stage only approved changes for review.

## Trust, Privacy & Cost

Hardware attestation is currently evidence-only (`overall: unverified`) until upstream verification contracts are published. See [SECURITY.md](../../SECURITY.md#verification-contract-blockers). The `private` profile fails closed by default. Opting in with `--allow-unverified` relaxes the launch check while keeping TEE filtering. `--e2ee` (v3 or v4) encrypts inference transport without independently proving remote enclave execution.

Live chats, smoke tests and each hosted reviewer can incur charges. Protect saved evidence and replies.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Launch refused** — Check the preflight errors. Keep the session closed if verification is required.
- **Encryption unavailable** — Run `agy-bridge doctor` to check the SDK, then confirm protocol support for the selected route.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 12 | Private Model Routing and Abliterated Open Weights | [Watch Ep 12](https://youtu.be/j7Z2LJlBhLg) |
| 13 | What Attestation and E2EE Actually Prove | [Watch Ep 13](https://youtu.be/f6UszxtrTCw) |
