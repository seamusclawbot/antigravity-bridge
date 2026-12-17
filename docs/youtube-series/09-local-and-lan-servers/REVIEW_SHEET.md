# Episode 09 Review Sheet — Connect Ollama, MLX, LM Studio & Your LAN Server

> **Subtitle:** Connect Antigravity to a model running on your laptop or workstation.  
> **Scenes:** 6 · **Spoken Words:** ~368 · **Est. Runtime:** ~2.5 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Where Is Your Model Running?)

**Heading:** Where Is Your Model Running?  
**Subheading:** Connect Antigravity to a model running on your laptop or workstation.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 09 · LOCAL & LAN`
- **Highlight:** Local presets
- **Highlight:** Trusted LAN hosts
- **Highlight:** Colab GGUF files

**Spoken Narration:**
> You've already got a model answering questions in a local chat window. How do you get Antigravity to use it for coding? First, check that the application is serving the model and that the server supports the tools your task needs. We'll start on this laptop, move to a spare workstation, then bring a smaller model home from Colab.

---

## Scene 2 · `02-presets` (`terminal` — Choose the Running Server)

**Heading:** Choose the Running Server  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Connect Antigravity to the model running in Ollama.”
- **Command:** `agy-bridge connect ollama`
- **Terminal Output:**
  ```text
  # Other local presets
  agy-bridge connect mlx
  agy-bridge connect lmstudio
  agy-bridge connect llama-server
  ```
- **Callout:** Default ports · Ollama 11434 · MLX and llama-server 8080 · LM Studio 1234

**Spoken Narration:**
> If you're using Ollama, start with the first command. For M L X or L M Studio, choose the matching line below instead. Each preset supplies the usual server address so the bridge can discover models. If yours doesn't appear, check the port in the server settings. You can also supply the exact model name the server reports to skip discovery.

---

## Scene 3 · `03-preview` (`architecture` — Preview a Custom Server)

**Heading:** Preview a Custom Server  
**Subheading:** Use the API base address and an explicit model ID.

**On-Screen Copy & Visuals:**
- **Flow:** **Custom port** (127.0.0.1:9000/v1) → **local-model run** (--model coder --dry-run) → **Token limits** (8192 context · 2048 output)
- **Caption:** Remove --dry-run to launch. Output is capped at half the context.

**Spoken Narration:**
> What if your server listens on a different port? Use local model run with its base address. A dry run lets you preview the settings before launching. Suppose the loaded model has room for eight thousand one hundred ninety two tokens. Reserving two thousand forty eight for the answer leaves space for instructions, code and tool results. Shorten the input if that space fills up.

---

## Scene 4 · `04-lan` (`terminal` — Use a Spare Workstation)

**Heading:** Use a Spare Workstation  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Use the coding model on my trusted workstation.”
- **Command:** `agy-bridge connect llama-server --allow-lan \`
- **Terminal Output:**
  ```text
    --url http://lobster.local:8080/v1 --model coder \
    --context 8192 --max-output 2048
  ```
- **Callout:** lobster.local is an example hostname. Plain HTTP sends data in the clear.

**Spoken Narration:**
> Now imagine the larger model lives on a workstation you've named Lobster. That's a name you gave a computer on your network. There's no built-in Lobster command. Use the llama server preset with explicit permission to reach the local network. Substitute your own private address and model name. Check the destination carefully because plain web traffic in this example travels without encryption.

---

## Scene 5 · `05-gguf` (`terminal` — Run a Smaller Colab Model Locally)

**Heading:** Run a Smaller Colab Model Locally  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Use my downloaded model and show me local usage.”
- **Command:** `agy-bridge local-model run --url http://127.0.0.1:8080/v1 \`
- **Terminal Output:**
  ```text
    --model coder --context 8192 --max-output 2048
  # After the session
  agy-bridge ledger
  ```
- **Callout:** Local inference logs $0. Estimated savings exclude hardware and electricity.

**Spoken Narration:**
> If you shrank a model in Colab, download the finished G G U F file and check that it fits in memory. Load it in a compatible llama server on your laptop, give it the alias coder, and set the context size shown here. The bridge connects to that running process. Try a small coding question, then open the ledger to inspect local usage.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Check the Destination Before You Code  
**Subheading:** Loopback keeps inference on this machine. LAN requests reach another host.

**On-Screen Copy & Visuals:**
- **Takeaway:** Start the server and confirm tool support
- **Takeaway:** Use your own trusted host for LAN access
- **Takeaway:** Match token limits to the loaded model
- **Next Episode:** Episode 10 · Reuse Codex, Claude Code & Grok Subscriptions
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> You can now tell where a coding request goes by checking the server address. Loopback keeps inference on your laptop, even if you prepared the file in Colab. Colab itself is external, so keep confidential code out of that notebook. Next time we'll look at using a signed-in subscription when you want another opinion on public code.

---
