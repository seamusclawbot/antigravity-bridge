# Private Non-Chat TEE Utilities · UC08

## Developer Problem & Why It Matters

A screenshot, a code search and a voice memo each need different input. Send just the relevant file or directory and keep the search index beside the code.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Read the error in this screenshot and identify the affected field. | Checks the image and sends it with a focused question. |
| Index the source directory so I can search by behavior. | Skips sensitive file patterns and binaries, then stores chunks and vectors locally. |
| Where does the proxy choose a fallback after a rate limit? | Ranks local matches by cosine similarity and reranks the best candidates. |
| Transcribe my English implementation notes and copy the text. | Checks the recording, requests a transcript and tries the system clipboard. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC08.1 · Screenshot analysis

**What the user actually prompts (1–2 lines)**

> Read the error in this screenshot and identify the affected field.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Crop the screenshot first. `vision` checks the image format and uses `Qwen/Qwen3-VL-30B-A3B-Instruct` by default. Ask for the exact wording so you can search for it later.

```sh
agy-bridge vision error.png --prompt 'Quote the error and name the field beside it.'
```

### UC08.2 · Semantic code indexing

**What the user actually prompts (1–2 lines)**

> Index the source directory so I can search by behavior.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`search index` automatically skips `.env` files, recognized key files and binaries. It splits eligible text into overlapping chunks and sends them to `Qwen/Qwen3-Embedding-0.6B`. The local database here is `src/.agy_search_index.sqlite`.

```sh
agy-bridge search index src
```

### UC08.3 · Semantic query and reranking

**What the user actually prompts (1–2 lines)**

> Where does the proxy choose a fallback after a rate limit?

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`search query` sends the question for embedding and compares its vector with the index locally. The first command sends up to ten candidates to `Qwen/Qwen3-Reranker-0.6B` and returns three matches. Choose the second to skip sending candidate text again.

```sh
agy-bridge search query 'Where does the proxy retry after HTTP 429?' --dir src --candidates 10 --top-k 3
agy-bridge search query 'Where does the proxy retry after HTTP 429?' --dir src --no-rerank
```

### UC08.4 · Audio transcription

**What the user actually prompts (1–2 lines)**

> Transcribe my English implementation notes and copy the text.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`transcribe` sends the recording to `openai/whisper-large-v3`. Supply a language hint when known. Check technical terms before pasting the transcript into an issue.

```sh
agy-bridge transcribe notes.m4a --language en --copy
```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md) and substitute your own paths. `agy-vision` is a generated `nearai-pro` plugin skill. `search` and `transcribe` are CLI workflows without separate generated skills.

## Trust, Privacy & Cost

These workflows require TEE-classified models. Hosted image, embedding, reranking and audio requests can incur charges. Review source files for embedded secrets even when filenames pass the filters. Keep the SQLite index out of version control and consider clipboard history before copying private notes.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Index missing** — Point `--dir` at the indexed directory. If you chose `--index`, use the same database path for both commands.
- **Reranker skipped** — Read the warning. Results fall back to cosine similarity order.
- **Clipboard unavailable** — Run without `--copy` and use the printed transcript.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 14 | Analyze Screenshots, Search Code & Transcribe Audio | [Watch Ep 14](https://youtu.be/OKBIONWdFHM) |
