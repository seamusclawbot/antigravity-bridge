# Decide whether a private route meets your requirements

Inspect what the bridge can establish about an inference destination before sending a prompt. You can separate a catalog label, a hardware report and the evidence for one particular reply.

**Before you start** — Have Google Antigravity installed, Python 3.10+ and the bridge. Offline route inspection needs no key or local server. Configure a NEAR AI key for live checks. Optional encryption requires Python 3.12+ and the encryption extra.

## Start with the route

Run `agy-bridge privacy explain private --json` and inspect the model destinations. A trusted execution environment (TEE) aims to isolate a workload from the surrounding host. A TEE-classified model is a candidate for that environment. The catalog entry alone cannot prove where your request ran.

Some open models are described as abliterated because modifications reduce refusal behavior. That property concerns response behavior. It says nothing about confidentiality, accuracy or whether the operator retains logs. Apply the same input and output review you would use for other models.

## Read the evidence in order

The following checks contact NEAR AI. Use a public model identifier available in your catalog.

```bash
agy-bridge attest-route-check Qwen/Qwen3.8-27B
```

Inspect the reported route and any missing prerequisites. Stop here if the intended model differs from the one you approved.

```bash
agy-bridge attest-evidence Qwen/Qwen3.8-27B
```

Read the individual evidence fields alongside the overall result. NEAR AI attestation is currently evidence-only. The complete chain linking the gateway to the intended model workload remains unresolved, including production policy pins. Expect `overall: unverified` even when individual checks succeed.

```bash
agy-bridge verify-chat Qwen/Qwen3.8-27B
```

This sends a test prompt and can incur inference charges. Review the response evidence and any signature checks. A valid signature alone cannot establish every link between an approved workload and this exchange.

## Understand the launch decision

Run `agy-bridge run private` to check enforcement. The profile requires attestation and fails closed by default. While the verdict is unverified, expect the bridge to stop before opening a private chat. If policy requires verified execution, stop here.

For an explicitly authorized experiment with public data, `--allow-unverified` overrides the launch gate while keeping TEE classification filtering. It leaves the evidence verdict unchanged. Never use this exception to satisfy a verified-only requirement.

For supported NEAR-hosted enclave models, install `pip install 'agy-bridge[e2ee]'`. The `--e2ee` option encrypts request and response bodies between the proxy and enclave. Use it only on supported routes. External partner models do not gain this protection. Encryption and workload verification answer different questions.

## Check separate workload reports

Use `agy-bridge attest gcp-cs --help` for Google Confidential Space evidence requirements. Check the expected image and audience against independent deployment records. Use `agy-bridge attest ita --help` for Intel Trust Authority reports with operator-approved policy identifiers. These checks concern the supplied workloads. See [SECURITY.md](../../SECURITY.md) for scope and limitations.

## Try a public example

On an approved route open Antigravity and ask “Reply with the word TEST.” Check for the reply and inspect the associated route record. For private utilities, inspect `agy-bridge vision --help`, `agy-bridge search --help` or `agy-bridge transcribe --help` first. Images, queries and recordings can leave your computer and incur charges. Review each destination independently.

**Undo / Reset** — Close the experimental session and remove any override from saved launch commands.
