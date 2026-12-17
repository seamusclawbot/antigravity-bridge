# Episode 16 Review Sheet — Browse Hugging Face & Run Any Model on a Colab GPU

> **Subtitle:** Pick from Hugging Face and code in Antigravity with one prompt  
> **Scenes:** 6 · **Spoken Words:** ~397 · **Est. Runtime:** ~2.6 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Why Hugging Face on Colab?)

**Heading:** Run Any Hugging Face Model on Colab  
**Subheading:** Browse the catalog, pick a model, and start coding with one plain-English prompt.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 16 · HUGGING FACE ON COLAB`
- **Highlight:** Browse live Hugging Face models
- **Highlight:** Tap monthly Colab GPU units
- **Highlight:** One plain-English launch prompt

**Spoken Narration:**
> A brand-new open-weight model drops on Hugging Face, and you want to try it inside Antigravity right away without buying a GPU or setting up servers by hand. If you subscribe to Google AI Pro or Ultra, you already get a monthly allowance of free Colab GPU compute units. With Antigravity Bridge, you can browse Hugging Face, pick the exact model you want, and run it in Antigravity with just a short sentence.

---

## Scene 2 · `02-browse-hf` (`terminal` — Browse & Pick a Model)

**Heading:** Browse & Pick From Hugging Face  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Show me popular Qwen models on Hugging Face.”
- **Command:** `agy-bridge colab list-hf Qwen2.5 --open-only --limit 5`
- **Terminal Output:**
  ```text
   #  Model ID                      Size  Suggested GPU      DLs
   -------------------------------------------------------------
   1  Qwen/Qwen2.5-7B-Instruct       ~7B  T4 (16 GB)        4.7M
   2  Qwen/Qwen2.5-0.5B-Instruct   ~0.5B  T4 (16 GB)        3.6M
   3  Qwen/Qwen2.5-1.5B-Instruct   ~1.5B  T4 (16 GB)        3.4M
   4  Qwen/Qwen2.5-3B-Instruct       ~3B  T4 (16 GB)        2.2M
   5  Qwen/Qwen2.5-0.5B            ~0.5B  T4 (16 GB)        1.3M
  ```
- **Callout:** You just ask in plain English—Antigravity pulls the live Hugging Face list for you.

**Spoken Narration:**
> Start by asking Antigravity what is available. Just type, Show me popular Qwen models on Hugging Face. Behind the scenes, Antigravity Bridge queries the live Hugging Face catalog and shows you a clean numbered list with model sizes and suggested Colab GPUs. You do not have to guess repo names or memory requirements. You just pick a model from the list.

---

## Scene 3 · `03-one-prompt` (`prompt_vs_tool` — One Sentence Launches It)

**Heading:** One Sentence Launches the GPU  
**Subheading:** Say which model you want—Antigravity Bridge handles the plumbing.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Run Qwen2.5-7B-Instruct on the Colab GPU that fits it best.”
- **Automated Step:** ✓ Checks VRAM fit and picks the right Colab GPU
- **Automated Step:** ✓ Sets up the inference server inside Colab
- **Automated Step:** ✓ Secures the link with a temporary token and HTTPS tunnel
- **Automated Step:** ✓ Connects Antigravity and syncs context budgets
- **Automated Step:** ✓ Starts an automatic serving safety timer

**Spoken Narration:**
> Once you pick a model, say Qwen 2.5 7B Instruct, all you have to type is, Run Qwen 2.5 7B Instruct on the Colab GPU that fits it best. That is it. Behind the scenes, Antigravity Bridge checks how much GPU memory the model needs, prepares the Colab server, creates a one-time access token and temporary HTTPS link, updates Antigravity's settings so your context window works cleanly, and sets a safety timer.

---

## Scene 4 · `04-under-the-hood` (`architecture` — Behind the Scenes)

**Heading:** Behind the Scenes (Optional Peek)  
**Subheading:** You don't need to configure any of this—it happens automatically.

**On-Screen Copy & Visuals:**
- **Flow:** **Antigravity** (CLI · IDE · Desktop App) → **Antigravity Bridge** (Automatic sizing, proxy & budget sync) → **Google Colab GPU** (Your chosen Hugging Face model)
- **Caption:** You type one sentence—the bridge automates the entire setup and connection.

**Spoken Narration:**
> If you are curious how it works under the hood, here is the path, though you never need to wire or remember any of these pieces just to use it. Your prompts stay in Antigravity on your machine. Antigravity Bridge acts as a lightweight local translator, syncing model limits and forwarding your requests securely over HTTPS to the Hugging Face model running on your Colab GPU.

---

## Scene 5 · `05-wrap-up-and-rules` (`trust_boundary` — Two Simple Things to Remember)

**Heading:** Isolated GPUs & Smart Habits  
**Subheading:** Colab isolates your model on a dedicated GPU—just keep ultra-sensitive secrets local and close when done.

**On-Screen Copy & Visuals:**
- **✓ Dedicated, isolated ephemeral GPU:** Your own dedicated GPU runs your own model—no shared vendor LLM API sees your prompts, and the VM is wiped and disposed of on teardown.
- **⚠ Keep ultra-sensitive secrets local:** Because Google Cloud still hosts the VM (unlike a hardware-attested TEE), keep private keys and regulated secrets off Colab.
- **✓ Finish with one prompt:** Just say: "Shut down the Colab server and close the GPU runtime."
- **⚠ Preserve monthly compute units:** Confirm the Colab runtime disconnects so idle GPUs don't keep billing units.

**Spoken Narration:**
> Colab gives you a strong privacy advantage over a shared vendor LLM API: your model runs on your own dedicated, isolated GPU, and the VM is wiped and disposed of before reuse. Because Google Cloud still hosts the VM, keep private keys and regulated secrets local. When you finish coding, simply tell Antigravity to shut down the Colab server and close the GPU runtime so you preserve your monthly compute units.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Your IDE, Any Open Model  
**Subheading:** Browse Hugging Face, pick a model, and code on a Colab GPU in minutes.

**On-Screen Copy & Visuals:**
- **Takeaway:** Browse Hugging Face right from Antigravity
- **Takeaway:** Pick and launch any model with one plain-English prompt
- **Takeaway:** Let Antigravity Bridge handle all the GPU plumbing automatically
- **Next Episode:** Episode 17 · Will This Hugging Face Model Fit? (Fit & Mode A)
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> That is all it takes. Browse Hugging Face right inside Antigravity, pick the model you want with a single sentence, and let Antigravity Bridge take care of the rest. Next time, we will check whether a Hugging Face model fits your GPU before spinning anything up and run a quick Mode A smoke test.

---
