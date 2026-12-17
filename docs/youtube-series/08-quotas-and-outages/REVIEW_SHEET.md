# Episode 08 Review Sheet — Keep Coding Through Model Quotas and Outages

> **Subtitle:** Choose when to retry, switch models or start a separate session.  
> **Scenes:** 6 · **Spoken Words:** ~365 · **Est. Runtime:** ~2.4 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — When Your Model Stops Answering)

**Heading:** When Your Model Stops Answering  
**Subheading:** Choose when to retry, switch models or start a separate session.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 08 · QUOTAS & OUTAGES`
- **Highlight:** Bound retries
- **Highlight:** Preserve TEE trust
- **Highlight:** Switch endpoints

**Spoken Narration:**
> You're halfway through writing a test when the model hits a rate limit. Do you wait, try another model, or move to a different provider? The answer depends on what failed and whether any of the reply reached you. Let's walk through a short interruption, a model that keeps failing, and a server that won't answer at all.

---

## Scene 2 · `02-proxy` (`architecture` — Before the First Word Arrives)

**Heading:** Before the First Word Arrives  
**Subheading:** Keep the proxy enabled for automatic failover.

**On-Screen Copy & Visuals:**
- **Flow:** **Request fails** (429 · 502 · 503 · 504) → **Circuit breaker** (Tracks each model separately) → **Eligible backup** (Check trust before switching)
- **Caption:** Transport failures also qualify before streaming starts. The --direct option bypasses the proxy.

**Spoken Narration:**
> While you're still waiting for the first part of a response, the gateway proxy can switch models after a transport failure or one of the four status codes on screen. Those include rate limits and temporary gateway errors. A circuit breaker tracks each model separately, so the proxy can skip an unhealthy primary on later requests and try an eligible backup.

---

## Scene 3 · `03-trust` (`comparison` — Which Backups Qualify?)

**Heading:** Which Backups Qualify?  
**Subheading:** GatewayProxy checks the trust tier of the primary.

**On-Screen Copy & Visuals:**
- **Columns:** Eligible backups | Excluded backups
  - TEE primary · TEE only · External and unknown
  - External primary · External or TEE · Unknown
  - Unknown primary · Unknown, external or TEE · None by tier alone

**Spoken Narration:**
> Suppose your primary model runs in a trusted execution environment. Even if an external model is ready right now, the proxy won't send that request to it. Only another model in the trusted tier qualifies. An external primary has more choices. If no backup qualifies, check the models in your profile before trying again. The frontier profile can include external destinations.

---

## Scene 4 · `04-backup` (`terminal` — Give Ollama a Backup)

**Heading:** Give Ollama a Backup  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Use the smaller Ollama model if the larger one fails.”
- **Command:** `agy-bridge connect ollama --model qwen3:8b --fallback qwen3:4b`
- **Terminal Output:**
  ```text
  # Custom server alternative
  agy-bridge local-model run --url http://127.0.0.1:8080/v1 \
    --model primary --fallback backup
  ```
- **Callout:** All fallback IDs must be served by the same endpoint.

**Spoken Narration:**
> Here we have two models available through one Ollama server. The smaller model can take over if the larger one fails and the server still responds. Both connect and local model run accept a list of backup names separated by commas. Replace the examples with names your server actually advertises. If both fail, check for a shared account limit or an unreachable server.

---

## Scene 5 · `05-retry` (`terminal` — Set a Limit on Waiting)

**Heading:** Set a Limit on Waiting  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Retry my test request twice if the service is busy.”
- **Command:** `agy-bridge pro exec --max-retries 2 --budget balanced \`
- **Terminal Output:**
  ```text
    --prompt 'Suggest a test for an empty queue.'
  # Separate request with retries disabled
  agy-bridge pro exec --budget cheap --max-retries 0 \
    --prompt 'Suggest a test for an empty queue.'
  ```
- **Callout:** The budget option selects a price tier. It sets no spending cap.

**Spoken Narration:**
> For a single task with pro exec, you can give a brief interruption time to clear. Two retries means three attempts in total, with a longer wait between attempts. The same four status codes trigger this backoff. If you decide to try the cheap tier afterward, that's a separate request. Check the selected model because price tiers can overlap and retries can cost money.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** When the Whole Server Is Down  
**Subheading:** Start a separate session on a reachable, approved endpoint.

**On-Screen Copy & Visuals:**
- **Takeaway:** Inspect interrupted streams before retrying
- **Takeaway:** Keep TEE requests on TEE backups
- **Takeaway:** For public work with a key, use agy-bridge connect openrouter --strict-dlp
- **Next Episode:** Episode 09 · Connect Ollama, MLX, LM Studio & Your LAN Server
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> If the server is down, changing models there won't help. For public work you could start a new OpenRouter session with its own key. Keep confidential material off that external route. If a reply stopped midway, inspect the partial output and any edits before resubmitting. Next time we'll connect to servers on your laptop and your local network.

---
