# Episode 14 Review Sheet — Analyze Screenshots, Search Code & Transcribe Audio

> **Subtitle:** Turn an upload error into a bug report with a code reference.  
> **Scenes:** 6 · **Spoken Words:** ~363 · **Est. Runtime:** ~2.4 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — The Error Vanished Too Quickly)

**Heading:** The Error Vanished Too Quickly  
**Subheading:** Turn an upload error into a bug report with a code reference.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 14 · NON-CHAT UTILITIES`
- **Highlight:** Read the screenshot
- **Highlight:** Find related code
- **Highlight:** Transcribe a memo

**Spoken Narration:**
> You tried to upload a file twice and a message flashed across the screen. Luckily, you caught a screenshot. You also recorded a quick voice memo describing what you clicked. Let's put both pieces into a useful bug report and find the code that handles the failure, even if the words on screen never appear anywhere in the source.

---

## Scene 2 · `02-terminal-vision` (`terminal` — Get the Exact Wording)

**Heading:** Get the Exact Wording  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Quote the error and name the field beside it.”
- **Command:** `agy-bridge vision error.png --prompt 'Quote the error and name the field beside it.'`
- **Terminal Output:**
  ```text
  # Default → Qwen/Qwen3-VL-30B-A3B-Instruct
  # Generated nearai-pro skill → agy-vision
  ```
- **Callout:** Keep the original wording for the issue.

**Spoken Narration:**
> Crop the image down to the upload field and the message beside it. Check the corners for account details before sending it. You can ask the generated vision skill in Antigravity or run the command shown here. The bridge checks the image format and sends the picture with your question. Compare the answer with the screenshot, especially any digits in the error code.

---

## Scene 3 · `03-workflow` (`prompt_vs_tool` — Index the Relevant Directory)

**Heading:** Index the Relevant Directory  
**Subheading:** Run agy-bridge search index src

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Index the source directory so I can search by behavior.”
- **Automated Step:** ✓ Skip .env files, known keys and binaries
- **Automated Step:** ✓ Split eligible text into overlapping chunks
- **Automated Step:** ✓ Request vectors from Qwen/Qwen3-Embedding-0.6B
- **Automated Step:** ✓ Store chunks and vectors in SQLite

**Spoken Narration:**
> Suppose the message says too many requests. The code might call that a rate limit. To search by meaning, start by indexing the source directory. The bridge skips environment files, recognized key files and binaries automatically. Read through the remaining files for embedded secrets first. The index stays on your computer, but chunks of source text travel to a hosted embedding model.

---

## Scene 4 · `04-terminal-search` (`terminal` — Find the Retry Decision)

**Heading:** Find the Retry Decision  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Find where uploads retry after a rate limit.”
- **Command:** `agy-bridge search query 'Where do uploads retry?' --dir src --candidates 10 --top-k 3`
- **Terminal Output:**
  ```text
  # Reranker → Qwen/Qwen3-Reranker-0.6B
  # Keep candidate text local during the query
  agy-bridge search query 'Where do uploads retry?' --dir src --no-rerank
  ```
- **Callout:** Open the matches and confirm which one handles uploads.

**Spoken Narration:**
> Ask where the uploader retries after a rate limit. The bridge sends the question for embedding, then compares its vector with the stored vectors locally using cosine similarity. Here we send up to ten promising chunks for a second ranking and ask for three results. To avoid sending those chunks again, skip reranking. The question still goes out for embedding.

---

## Scene 5 · `05-terminal-transcribe` (`terminal` — Recover the Click Sequence)

**Heading:** Recover the Click Sequence  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Transcribe my English voice memo and copy the text.”
- **Command:** `agy-bridge transcribe notes.m4a --language en --copy`
- **Terminal Output:**
  ```text
  # Hosted audio model → openai/whisper-large-v3
  ```
- **Callout:** search and transcribe are CLI workflows without generated skills.

**Spoken Narration:**
> Now listen to the memo and trim any unrelated conversation. Send the clip to Whisper with an English language hint. The copy option asks the bridge to put the transcript on your clipboard. If clipboard history is a concern, leave that option off and read the printed text. Check whether you said you clicked twice or the upload retried twice.

---

## Scene 6 · `06-outro` (`outro` — Write the Reproduction Steps)

**Heading:** Write the Reproduction Steps  
**Subheading:** Keep observations separate from possible causes.

**On-Screen Copy & Visuals:**
- **Takeaway:** Check the screenshot against the quote
- **Takeaway:** Confirm the code path in the source
- **Takeaway:** Review the transcript before sharing
- **Next Episode:** Episode 15 · Spend Less on AI and Understand Your Usage Ledger
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Put the clicks in order, quote the message, and link the relevant lines of code. Label the retry logic as a possible explanation until you can reproduce the failure. These utilities use models classified for trusted execution environments, and hosted requests can incur charges. Next time we'll look at how to choose a budget and read the usage ledger.

---
