# Live Screen-Captured Anchor Demo Blueprints

These three short (90–150s) **real screen-captured demos** complement the 34-episode Remotion archive by showing live state transitions inside Google Antigravity (CLI, IDE, and Desktop App).

## Recording Standards
- Show the **finished working state inside Antigravity in the first 10 seconds** before showing setup.
- Capture real terminal + real Antigravity IDE/App interactions (use Remotion only for callout captions or zooms if desired).
- Verify every CLI command passes `pytest tests/docs/test_doc_contracts.py` before recording.
- Link descriptions directly to `docs/QUICKSTART.md` or the matching `docs/workflows/*.md` guide—never to `docs/USE_CASE_MATRIX.md`.

---

## Anchor Demo 1 — Connect Local Ollama to Antigravity in 90 Seconds
- **Target Guide:** `docs/QUICKSTART.md` (Option B) & `docs/workflows/connect-a-model.md`
- **Prerequisites Visible on Screen:** Antigravity installed, Python 3.10+, `ollama serve` running with `qwen2.5-coder:7b` pulled.
- **0:00–0:10 Hook:** Antigravity answering a coding prompt against local `qwen2.5-coder:7b` with active Ollama server logs streaming alongside at `$0` API spend.
- **0:10–1:15 Live Steps:**
  1. `pip install agy-bridge`
  2. `agy-bridge doctor`
  3. `agy-bridge connect ollama`
  4. Ask `"Reply with LOCAL READY"` inside Antigravity and show both the chat response and Ollama request log.
- **1:15–1:30 Undo / Clean Exit:** Exit the session cleanly; confirm normal Gemini Antigravity sessions remain untouched.

---

## Anchor Demo 2 — Keep Gemini & Add Specialist Agents (2 Minutes)
- **Target Guide:** `docs/QUICKSTART.md` (Option A) & `docs/workflows/add-a-specialist.md`
- **Prerequisites Visible on Screen:** Working Antigravity IDE/App session with Gemini + `NEAR_AI_KEY` (or signed-in `codex` / `grok` CLI).
- **0:00–0:10 Hook:** Gemini in Antigravity IDE delegating an algorithmic review subtask to `nearai-deepseek` (or `codex-astra`) and returning the specialist finding inline.
- **0:10–1:45 Live Steps:**
  1. `agy-bridge pro setup --dry-run`
  2. `agy-bridge pro setup`
  3. Open a new Antigravity chat and prompt: *"Ask nearai-deepseek to analyze the algorithmic complexity of this function without editing files."*
  4. Show the subagent invocation and response inside Antigravity.
- **1:45–2:00 Undo / Clean Exit:** Show `agy-bridge pro uninstall` for clean one-command removal.

---

## Anchor Demo 3 — Multi-Provider Code Review & `/swarm` Team With a `$2` Cap (2.5 Minutes)
- **Target Guide:** `docs/workflows/review-code.md`, `docs/workflows/build-a-swarm.md`, and `docs/guides/assistant.md`
- **Prerequisites Visible on Screen:** Git repo with a real staged diff (`git diff --staged`) + configured providers.
- **0:00–0:15 Hook:** Consolidated **Consensus Issues vs. Unique Catches** diff review report beside the Antigravity Bridge Assistant side pane.
- **0:15–2:15 Live Steps:**
  1. `agy-bridge diff-review --staged --preset fast`
  2. `agy-bridge ui setup` and open `open_agy_bridge_assistant` in Antigravity IDE/App to inspect Team and Usage.
  3. `agy-bridge run swarm-budget --max-spend-usd 2.0` to demonstrate hard per-session `SpendFuse` protection.
- **2:15–2:30 Undo / Clean Exit:** Exit the session and show `agy-bridge ledger --by-peer --window 24h`.
