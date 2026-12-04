> How to run this phase: tell Claude Code "Start Phase 0, task P0.1". It must do ONE task, then stop, explain in simple words what it did, update docs/PROGRESS.md, and suggest a commit message. It never runs git commit or git push; you commit.

# Phase 0: Spikes (3-5 days)

**Goal:** remove every "not verified" item in the spec before building. No product code.

**You will learn:** HubSpot private apps and scopes, webhooks, what a CRM write really looks like.

**Manual steps (you):**
1. Create a free HubSpot developer account and a developer test account.
2. Create a private app (legacy private app) with scopes for contacts and tasks and notes. Copy the token into `.env` as `HUBSPOT_TOKEN`.
3. Install a free tunnel tool (cloudflared or ngrok; read its free-tier terms).
4. Get a free Gemini or Groq key into `.env`.

**Prompts:**

**P0.1** *(scaffold spikes)*
```
Plan only. Create a spikes/ folder with a README listing these spike questions, each with a pass/fail result and a place for notes. Do not write the scripts yet.
1. Can I create, read, and batch-update contacts with my private app token?
2. Does propertiesWithHistory return prior values after an update?
3. Can I create a task and a note associated with a contact, and later find them by a marker string like [leadlift:<id>] embedded in the body?
4. Can I receive webhooks (contact creation and propertyChange) through a public HTTPS tunnel? Which private-app or developer-platform path works on my account?
5. What exactly is the webhook signature scheme (v1 vs v3)? Read the official request-validation docs and write down the algorithm.
6. Does the batch upsert field objectWriteTraceId do anything useful for tracing writes?
7. Does a free LLM API return reliably valid JSON for a Pydantic schema?
Show me the plan and wait.
```

**P0.2** *(CRM spikes)*
```
Implement spikes 1, 2, 3 and 6 as small standalone scripts in spikes/ using httpx and the token from .env. Use only synthetic contacts. Print results, never the token. Record the outcome of each in docs/decisions.md with the date and exact API responses (redacted). If something fails, tell me what the docs say and propose an alternative rather than guessing.
```

**P0.3** *(webhooks)*
```
Implement spikes 4 and 5. Write a minimal FastAPI app that logs raw webhook bodies and headers to a file, verifies the signature using the scheme documented officially (cite the doc URL), and responds 200 quickly. I will start the tunnel and configure the subscription. After I create a contact in HubSpot, analyse the logged events: how many events fire, in what order, which fields are unique, and whether eventId repeats. Write findings to docs/decisions.md.
```

**P0.4** *(LLM spike)*
```
Implement spike 7: call the free LLM API with a Pydantic schema for a follow-up proposal and run it 20 times on 5 fake leads. Report the valid-JSON rate, latency, and rate-limit behaviour. Build a thin provider interface so I can swap between Gemini, Groq, and local Ollama. Record limits and the date in docs/decisions.md.
```

**Done when:** every spike has a recorded answer; you know which webhook path works; you know whether marker lookup works.

**Phase report prompt:**
```
Write docs/phase-reports/phase-0.md in simple language: what each spike tested, what we learned, what changed in the plan, what remains uncertain, and what Phase 1 will build and why. Update docs/SPEC.md only through an ADR.
```

**Next:** Phase 1 builds the skeleton on the verified facts.
