# Episode 30 Review Sheet — Go 100% Offline With Gemma 4, LiteRT-LM & Local Search

> **Subtitle:** Keep a code search and a short voice memo on your machine.  
> **Scenes:** 6 · **Spoken Words:** ~427 · **Est. Runtime:** ~2.8 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-title` (`title` — Search without a connection)

**Heading:** Search without a connection  
**Subheading:** Keep a code search and a short voice memo on your machine.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 30`
- **Highlight:** Keep both search steps local
- **Highlight:** Check WAV duration
- **Highlight:** Purge derivative data

**Spoken Narration:**
> You're on a flight with a repository, a short voice memo and a bug in the upload queue. You want to find the retry logic without sending a question or source code to a hosted service. Before boarding, stage the weights and inference binaries and start your local servers. We'll keep generation, embeddings and retrieval on loopback and check one easy way audio can break that promise.

---

## Scene 2 · `02-prompt_vs_tool` (`prompt_vs_tool` — Keep retrieval on loopback)

**Heading:** Keep retrieval on loopback  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Find where we retry a failed upload.”
- **Automated Step:** ✓ search index src --backend local --per-model-index
- **Automated Step:** ✓ search query 'retry' --dir src --backend local --per-model-index --no-rerank
- **Automated Step:** ✓ Skip .env and recognized keys

**Spoken Narration:**
> Index the source directory using the local backend. EmbeddingGemma 2 turns overlapping chunks into vectors and Bridge saves them in SQLite. A separate index per model keeps incompatible vectors apart. The scanner skips environment files, recognized keys and binaries. Review ordinary source files for embedded secrets yourself. Repeat the local backend and per model options on the query and disable reranking to avoid sending candidate code to another service.

---

## Scene 3 · `03-terminal` (`terminal` — Check the hardware first)

**Heading:** Check the hardware first  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Command:** `agy-bridge local-model silicon --json`
- **Terminal Output:**
  ```text
  Apple Silicon · ANE
  NVIDIA · TensorRT-RTX
  Intel · OpenVINO NPU
  ```

**Spoken Narration:**
> How do you choose a runtime before the trip? Run local model silicon for an offline inventory of accelerators and inference binaries. Add JSON for a machine readable report. Look for Apple Silicon and its Neural Engine, NVIDIA TensorRT for RTX or Intel OpenVINO support for the neural processor. Detection is a starting point. Test a representative prompt with your intended context length while you can still adjust the setup.

---

## Scene 4 · `04-comparison` (`comparison` — Prepare weights in advance)

**Heading:** Prepare weights in advance  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Columns:** Preparation | Destination
  - colab fit · --target apple-ane · Apple
  - colab fit · --target nvidia-rtx-16 · NVIDIA
  - colab fit · --target intel-npu · Intel
  - Local runtime · connect litert · LiteRT-LM
  - .litertlm · colab shrink-hf / finetune-hf · --litertlm

**Spoken Narration:**
> Choose the corresponding hardware target in Colab fit during preparation. Remember that Colab is an external, non-TEE service, so keep inputs public or sanitized. If you're shrinking a Hugging Face model or fine tuning one, the LiteRT option attempts an additional export alongside formats such as GGUF and MLX. Check that the artifact actually exists. Load compatible weights in a local LiteRT LM server and use connect litert. Finish any hosted work and downloads before switching to the offline workflow.

---

## Scene 5 · `05-trust_boundary` (`trust_boundary` — Where does the memo go?)

**Heading:** Where does the memo go?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **✓ Gemma 4:** inspect_local_audio_budget() · WAV ≤ 30 s
- **⚠ transcribe:** TEE-classified · overall: unverified · openai/whisper-large-v3
- **⚠ Network:** --allow-lan extends beyond localhost

**Spoken Narration:**
> For the memo, Gemma 4 local audio accepts at most thirty seconds per segment. The local audio budget helper reads WAV duration offline. Compressed audio may return an unknown duration, so convert and split it before local inference. Bridge transcribe sends audio to a remote, TEE-classified Whisper model—still evidence-only with overall unverified until upstream verification contracts publish. That's an option for longer recordings only when sending them off the device is approved.

---

## Scene 6 · `06-outro` (`outro` — Retire the index too)

**Heading:** Retire the index too  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Takeaway:** search status --dir . (or --index FILE)
- **Takeaway:** search purge --dir . (or --index FILE)
- **Takeaway:** Choose --path-pattern, --older-than or --all
- **Next Episode:** 31 · Graduate a local model
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC, NEAR AI, or other third-party providers.

**Spoken Narration:**
> Loopback inference makes zero cloud calls and relies on a machine you operate without hardware attestation. Allowing LAN hosts expands that boundary. Keep remote Auto safety checks out of the offline session too. Finally, inspect search status. Even after deleting a source file, its text can survive in the database. Point purge at the same index and remove matching paths, age out stale chunks or delete the whole index.

---
