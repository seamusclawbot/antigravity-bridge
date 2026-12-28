# Security and deployment brief

Antigravity Bridge lets teams keep Google Antigravity as their development environment while choosing where individual model requests run. The deployment decision is whether each destination may receive the specific code, prompts and tool results involved in a task.

**Before you start** — A pilot requires Google Antigravity installed and Python 3.10+. Inspect routes offline without credentials. Live trials require an approved provider account or a local inference server with an approved model.

## Request path

The bridge launches the CLI, IDE or Desktop App with a selected profile. A loopback proxy handles model routing and parameter compatibility. A local listener can forward requests to an external service. Inspect the final upstream address, fallback options and optional filtering services before approving the configuration.

A local model server can keep inference on a managed workstation. Review other enabled services separately, including editor features, remote embeddings and delegated tools. For a LAN deployment, document the machine owner, transport protection and retention policy. Restrict access to the intended clients.

## Trust decisions

| Destination | Approval question |
|---|---|
| Local workstation | Who controls the server, model files and logs? |
| Hosted model | Which provider receives the conversation and what retention terms apply? |
| TEE-classified route | Does available evidence meet the organization’s verification requirement? |
| GPU notebook | Can the job run entirely on public weights and sanitized inputs? |
| External agent | Which tools, files and account permissions can it reach? |

NEAR AI evidence currently leaves the overall verification result unverified. The private profile blocks launch when required attestation cannot be established. Keep this gate in place for verified-only workloads. Optional encrypted inference on supported models protects message bodies in transit to the enclave. It does not establish the missing chain of evidence. Review [security boundaries](../../SECURITY.md) with the deployment owner.

## Operational controls

Use [route inspection](../workflows/control-data-and-spend.md) during change review. Test local secret blocking with synthetic fixtures. Semantic filtering adds another recipient and requires its own review. Restrict external MCP clients to the smallest tool allowlist that supports the task.

Set session spending limits for routed workloads and reconcile ledger estimates with provider invoices. Track notebook runtimes and subscriptions independently. Assign an owner to terminate compute resources after each trial. Treat review reports, screenshots and diagnostic exports as potentially sensitive artifacts.

## Pilot and rollback

Choose a public repository and a representative patch. Record the selected profile, model identifiers, allowed recipients, expected cost and acceptance criteria. Launch an isolated editor window and ask Antigravity “Identify one missing test for this patch without editing files.” Confirm the expected route, inspect the answer and compare recorded usage with the provider account.

Repeat the trial after changes to model identity, fallback configuration or access policy. Require a named reviewer to approve exceptions before expanding access to internal repositories.

**Undo / Reset** — Close pilot sessions, remove pilot integrations, release runtimes and revoke trial credentials through their issuing accounts.

See the [architecture guide](../internals/architecture.md) for implementation details and the [capability matrix](../reference/capability-matrix.md) for coverage.
