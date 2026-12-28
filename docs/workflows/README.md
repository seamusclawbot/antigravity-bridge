# Choose your next Antigravity workflow

Start with the decision you want to make in your current project. Each path includes a small experiment you can check before changing how you work.

[Supported Model Suppliers](../guides/model-suppliers.md) — Compare accounts, costs and privacy.

**Before you start** — Have Google Antigravity installed, Python 3.10+ and the [bridge CLI](../QUICKSTART.md). The initial checks need no API key or server. Choose a running model server for local inference or credentials for the providers you intend to call.

## Where are you stuck?

### I want another model in the picker

[Connect a model](connect-a-model.md) if you want the new model to answer directly. Try an isolated window when comparing two providers so your usual workspace stays open. Compare the same short function in both sessions and check each provider log. If you only want occasional help with one kind of question, consider a specialist instead.

### I want Gemini to ask someone else

[Add a specialist](add-a-specialist.md) to keep the existing conversation and delegate a bounded task. Start with a public function and ask for a complexity estimate. If you already pay for a coding assistant, check which account the integration will use before submitting the first request.

### I need confidence in a patch

[Review code](review-code.md) when a change is ready for independent inspection. Stage a single concern and ask reviewers to identify a failing input. If you have already tried several fixes, use the debugging template with sanitized evidence to compare explanations before changing another file.

### I have several independent tasks

[Build a swarm](build-a-swarm.md) when work can proceed in parallel. Give each worker a separate question and a distinct output location. A coordinator can compare the reports without receiving every intermediate result. Start with read-only tasks to avoid overlapping edits.

### I need more memory

[Use a GPU](use-a-gpu.md) to compare local capacity with a hosted runtime. Check the intended context size before picking hardware. If the workload must eventually run offline, follow the [shrinking guide](../guides/llm-shrinking.md) and compare an exported model with your original test cases.

### I need to approve a route

[Control data and spend](control-data-and-spend.md) before sharing a patch or running parallel jobs. Follow [private routing and attestation](../guides/private-routing-and-attestation.md) if approval depends on where inference executes. Review each fallback as well as the first destination.

## Check your starting point

In a new Antigravity chat ask “Suggest a read-only test for a function that sorts integers. Use no files or tools.” Look for a small example with an expected result. Repeat it after following your chosen workflow so you can compare behavior.

**Undo / Reset** — Close the test chat and follow the selected guide’s reset step for persistent plugins or running services.

## Other ways to explore

Open the [Assistant](../guides/assistant.md) to inspect your team visually. For another editor see [MCP and integrations](../guides/mcp-and-integrations.md). Use [troubleshooting](../guides/troubleshooting.md) for launch problems, browse [videos](../videos/README.md) for demonstrations or find a named command and its [original recipe](../reference/capability-matrix.md) in the capability matrix.
