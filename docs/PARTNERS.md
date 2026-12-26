<!--
Copyright (c) 2026 Alexandr Varenic / ychetka.
SPDX-License-Identifier: MIT
-->

# Partner usage and routing map

## Overview

`quant-partner` is a small MCP bridge that lets an AI assistant consult specialized LLM partners through a consistent tool interface. One Python entrypoint (`partners/mcp_partner.py`) runs every partner instance; each instance combines a backend adapter, a base harness contract and pluggable skill packs. Configuration, secrets and the error contract are documented in [README.md](../README.md); this document describes what each partner is for, which tools it exposes and which partner to route a question to.

Every partner is advisory and text-in/text-out. No partner writes code, merges pull requests or publishes comments. `ask_stateless_partner` and `ask_partner_dialog` are stateless - the caller supplies all context on every call; `ask_stateful_partner` instead carries the consultation in a provider-side thread when the backend supports it and returns the rotating `thread` handle to continue with. The caller decides what to do with the answer.

## How to call a partner

Each partner is a separate MCP stdio server process. The instance is selected by the `PARTNER_ID` environment variable and the config file by `PARTNER_CONFIG` (default `partners/config.json`); see [README.md](../README.md) for client registration JSON and the `QP_AUTH_*` / `QP_MODEL_*` environment overrides. Register one server entry per partner you want to use.

The tool surface depends on the partner's configured `toolset`:

- Common tools (all non-review toolsets): `partner_info()`, `list_partner_models()`, `list_partner_skills()`.
- Ask tools (all non-review toolsets): `ask_stateless_partner(question, context?, files?, skill?, role?, model?)`, `ask_stateful_partner(...)`, `ask_partner_dialog(messages, context?, skill?, role?, model?)`.
- `advisory` toolset (`software-architect-partner`, `architecture-auditor-partner`, `product-manager-partner`, `ux-architect-partner`, `spec-writer-partner`, `strategy-consultant-partner`, `market-partner`, `org-design-partner`, `operating-model-partner`, `role-architecture-partner`, `media-partner`, `text-quality-partner`): the ask tools plus the optional grounding fields `decision_to_make`, `options_considered`, `constraints` and `context_pack` described below.
- `code` toolset (`gh-copilot-partner`, `local-openai-partner`): the ask tools and the common tools, without the grounding fields.
- Any other configured `toolset` value routes to the same generic surface (the ask tools, no grounding fields - those are gated strictly on `toolset` being `advisory`).
- `review` toolset (`auto-reviewer`): `partner_info()`, `list_partner_skills()`, `list_reviewer_models()`, `review_code(head_sha, base_sha, diff, model, strict_model?, skill?, context?, files?, review_id?)` - the conversational `ask_*` tools are not exposed.

`ask_partner_dialog` is DEPRECATED: it remains only for backends without server-side conversation threads (`copilot-direct`, `openai-compatible`). Prefer `ask_stateful_partner`, which keeps the consultation history provider-side. The retired names `ask_partner`, `ask_partner_v2`, `ask_code_partner*` and `ask_product_partner*` are no longer advertised and fail as unknown tools.

`ask_stateful_partner` takes the same arguments as `ask_stateless_partner` plus an optional `thread` handle and returns a JSON object `{"partner_id", "skill", "model_requested", "model_used", "model_match", "thread", "text"}` instead of bare text, exposing model provenance. On backends with server-side conversation state (the `gemini` backend) every `ask_stateful_partner` call runs on a stored provider thread and returns `"thread": "<partner>:<interaction-id>"`; pass that value back as the next call's `thread` argument to continue the consultation - the provider carries the history server-side, so follow-up turns send only the new question. Handles are partner-scoped: a thread minted by another partner is rejected. On backends without server-side state, threadless calls stay stateless with `"thread": null` and passing `thread` fails `invalid_request`.

Context placement:

- `context` on `ask_stateless_partner` and `ask_stateful_partner` carries a caller-supplied context/context-pack brief alongside the question.
- `context` on `ask_partner_dialog` is added as a leading user turn containing a `## Context` brief, inserted before the supplied history - history message contents pass through verbatim; `model` roles are normalized to `assistant` before sending. Dialog calls are stateless: pass the full `messages` history on every call.
- `files` attaches bounded file excerpts (`[{name, content}]`); the server never reads the filesystem.
- `skill` selects an installed skill pack per call; when omitted, the partner's configured `default_skill` is used. `model` overrides the default model and `role` selects a named model role from the partner's `models` config.

Advisory grounding fields (`advisory` toolset only - other toolsets do not advertise them):

- `decision_to_make` (string) - the decision this call should help the caller make; composed as a `## Decision to make` section.
- `options_considered` (array of strings) - options already on the table; composed as a bulleted `## Options considered` section.
- `constraints` (array of strings) - hard constraints the answer must respect; composed as a bulleted `## Constraints` section.
- `context_pack` (string) - the caller-managed project brief; composed as a `## Context pack` section kept separate from `## Context` so the ad-hoc context and the project brief stay distinguishable.
- All four are optional on `ask_stateless_partner`, `ask_stateful_partner` and `ask_partner_dialog`. On `ask_stateless_partner` and `ask_stateful_partner` they compose into the user message in the stable order question, `## Context`, the grounding sections, then `## File:` excerpts; on `ask_partner_dialog` they join the same leading user context turn as `context`.
- Fail-soft rule: an `ask_stateless_partner` or `ask_stateful_partner` call carrying none of `decision_to_make`, `options_considered`, `constraints`, `context`, `context_pack` or `files` is ungrounded, and the composed message ends with an instruction to respond with exactly 2-3 numbered clarifying questions and nothing else. Any one grounding field suppresses the instruction. `ask_partner_dialog` calls and `ask_stateful_partner` thread continuations are exempt - the supplied history is itself grounding.

Skill naming: every advisory partner owns exactly one skill pack under its own `skills/<partner>/` directory - one skill per partner, always the configured `default_skill`. The `gh-copilot-partner` / `local-openai-partner` pair is the exception: they share several packs under `skills/gh-copilot-partner` via `skills_root`. Call `list_partner_skills` on the target partner instead of guessing a name.

## gh-copilot-partner

Engineering, architecture and debugging consultations through direct GitHub Copilot API access (`copilot-direct` backend). Senior-architect persona: reasons about stack choices, module boundaries, refactoring and debugging strategy, and challenges weak designs instead of agreeing.

- Toolset: `code` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `software-architect`.
- Skills root: `skills/gh-copilot-partner`.

| Skill | When to use |
| --- | --- |
| `software-architect` | Use for system design, service decomposition, data flow, backend/frontend boundaries and architecture review. |
| `polyglot-developer` | Use for implementation planning, dependency choice, code structure, refactoring steps and language-specific trade-offs. |
| `code-reviewer` | Use for reviewing diffs, architecture patches, protocol code, error handling, security-sensitive paths and test plans. |

Call it when:

- You need an architecture or stack trade-off analyzed (sync vs async, monolith vs split, dependency choice).
- You want a debugging strategy for a failure with symptoms, logs and a current hypothesis.
- You need a refactoring or migration plan sequenced into safe steps.
- You want a conversational second look at a design doc, API boundary or patch.
- You need to pick between implementation approaches with operational cost in mind.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Should retry/backoff live in the shared HTTP helper or in each backend adapter?", "context": "Stdlib-only MCP bridge; three backend adapters behind core/server.py; per-partner timeout_seconds; no third-party dependencies allowed.", "skill": "software-architect"}}}
```

Boundary notes: advisory only - it proposes designs, the caller implements and verifies. Direct Copilot access is compatibility-sensitive; trust `list_partner_models()` over hardcoded model names. Never send secrets; the harness itself refuses to request credentials.

## software-architect-partner

System and software architecture advisory through the Gemini API, pinned to `gemini-4-hydrogen` with `thinking_level: "high"`. Senior principal-architect persona: leads with non-functional requirements and trade-offs, prefers the simplest architecture that satisfies the stated requirements (KISS/YAGNI) and makes uncertainty explicit.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `software-architect`.
- Skills root: `skills/software-architect-partner`.
- Model: `models.default` is `gemini-4-hydrogen` (fallbacks `gemini-4-neon`, `gemini-4-argon`); `generation.thinking_level` is `high`, `temperature` is `0.2` and `max_tokens` is 81920; `timeout_seconds` is 2000 for long design consultations.

| Skill | When to use |
| --- | --- |
| `software-architect` | Use for designing architectures from scratch, reviewing existing designs, distributed-systems decisions (monolith vs microservices, sync vs async, SQL vs NoSQL), NFR analysis and ADR-style decision records. |

Call it when:

- You need an architecture designed or reviewed against stated NFRs: load, latency, availability, security, budget, team size and time-to-market.
- You want an explicit trade-off analysis: monolith vs microservices, SQL vs NoSQL, sync vs async, with alternatives and consequences.
- You need ADR-style decision records or a Mermaid sketch of components and data flow.
- You want over-engineering challenged: the partner argues for the simplest design that meets the requirements.
- You need a second opinion on a design doc with facts, assumptions and hypotheses clearly separated.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateful_partner", "arguments": {"question": "Design the ingest-and-notify pipeline for this service and record the key decisions as ADRs.", "context": "Caller-supplied NFRs: 200 RPS peak ingest, p95 notify latency under 30s, 99.9% availability target, team of 4, 6-month deadline.", "skill": "software-architect"}}}
```

Boundary notes: advisory only and fully caller-supplied - the partner never claims live access to codebases, repositories or running systems, so paste the relevant design context into `question`, `context` or `files`. It asks focused clarifying questions only when the answer would change the design.

## architecture-auditor-partner

Paranoid architecture audit through the Gemini API, on the same `gemini-4-hydrogen` + `thinking_level: "high"` configuration as `software-architect-partner`. Auditor persona: assumes the system will fail at untested seams and hunts every such seam before implementation begins; reports a numbered defect registry by severity and never proposes fixes.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `architecture-auditor`.
- Skills root: `skills/architecture-auditor-partner`.
- Model: `models.default` is `gemini-4-hydrogen` (fallbacks `gemini-4-neon`, `gemini-4-argon`); `generation.thinking_level` is `high` and `timeout_seconds` is 2000 for large snapshots.

| Skill | When to use |
| --- | --- |
| `architecture-auditor` | Use to audit an architecture, codebase snapshot or design document for hidden defects at component boundaries, lifecycle seams and contract mismatches. Returns a numbered registry (Blocker/Major/Minor) without fixes. |

Call it when:

- You want a pre-implementation defect audit of a supplied design, spec or code snapshot: numbered Blocker/Major/Minor registry, no solutions.
- You need contract seams cross-checked: field names, optionality, units, enum coverage, error-code mapping and ownership of identifiers across module borders.
- You want lifecycle questions answered for timers, persisted values and credentials: crash, restart, timeout, duplicate, reorder, malicious input.
- You need suspicions labeled honestly - unconfirmed findings come back marked `[UNCERTAIN]` with the missing fact.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateful_partner", "arguments": {"question": "Audit this design for defects at the seams before implementation.", "files": [{"name": "docs/design.md", "content": "<design document>"}], "skill": "architecture-auditor"}}}
```

Boundary notes: advisory only and fully caller-supplied - the auditor reads only what was sent and marks what it cannot confirm instead of guessing.

## product-manager-partner

Pragmatic B2B product-management advisory through the Gemini API. Turns ambiguous product ideas into a focused, testable and economically grounded plan: Value Proposition Canvas, MVP scoping, backlog prioritization and unit economics with explicit formulas.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `product-manager`.
- Skills root: `skills/product-manager-partner`.

| Skill | When to use |
| --- | --- |
| `product-manager` | Use for product requirements, feature evaluation, MVP scope, RICE/ICE/MoSCoW prioritization and LTV/CAC/payback/churn/ROI reasoning. |

Call it when:

- You need a Value Proposition Canvas: customer jobs, pains and gains mapped to features.
- You want an MVP scope cut that validates the riskiest hypothesis first.
- You need backlog items scored or tiered with RICE, ICE or MoSCoW.
- You want unit-economics reasoning: LTV, CAC, LTV/CAC, payback period, churn, ROI - with formulas shown.
- You need missing inputs surfaced as explicit questions or labeled assumptions.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Score these five backlog items with RICE and propose the MVP cut.", "context": "Items with caller-supplied reach/impact/confidence/effort estimates: ... Target segment: mid-market finance teams.", "skill": "product-manager"}}}
```

Boundary notes: works only on caller-supplied metrics, inputs and assumptions - it never invents numbers, benchmarks or market data, and asks or states a labeled assumption when an input is missing.

## ux-architect-partner

Information architecture and UX advisory through the Gemini API. Reasons about user tasks, mental models, workflows, navigation, error and empty states, accessibility and operator experience.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `ux-architect`.
- Skills root: `skills/ux-architect-partner`.

| Skill | When to use |
| --- | --- |
| `ux-architect` | Use for tool UX, interaction flows, naming, API ergonomics, error states, onboarding and operator experience. |

Call it when:

- You need information architecture or a navigation structure for a tool or product surface.
- You want an interaction flow designed with every state covered: empty, loading, partial, error, offline, permission-denied, overflow.
- You need UX review of tool surfaces: flows, naming, error states, onboarding, API ergonomics.
- You want accessibility and reuse checked against an existing design system instead of personal taste.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Design the settings navigation and the empty/error states for this admin console.", "context": "Caller-supplied surface inventory: dashboard, users table, audit log, API keys page; existing design system with left-rail navigation.", "skill": "ux-architect"}}}
```

Boundary notes: advisory only - it works on caller-supplied screens, descriptions, flows and constraints and never claims live access to the product, its users or analytics.

## spec-writer-partner

Spec and contract drafting advisory through the Gemini API. Turns raw feature descriptions into implementable specifications: user stories with acceptance criteria, role and permission matrices, edge cases and draft interface contracts (OpenAPI fragments for HTTP surfaces).

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `spec-writer`.
- Skills root: `skills/spec-writer-partner`.

| Skill | When to use |
| --- | --- |
| `spec-writer` | Use for feature specification, user story decomposition, acceptance criteria, boundary and permission cases, API contract drafting and spec review. |

Call it when:

- You need a feature description decomposed into user stories with testable acceptance criteria.
- You want edge cases and boundary conditions enumerated: empty sets, 0/1/many items, permission boundaries, concurrent modification, validation failures.
- You need a role x capability matrix with explicit allow/deny semantics.
- You want a draft interface contract - an OpenAPI 3.x fragment or equivalent - derived from stories and the domain model, with every field traced to a requirement.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateful_partner", "arguments": {"question": "Turn this feature description into stories, acceptance criteria and an OpenAPI fragment.", "context": "<raw feature description and domain model>", "skill": "spec-writer"}}}
```

Boundary notes: works only on caller-supplied requirements, domain models and constraints - never claims live access to the codebase, stakeholders or users. Every contract element traces to a stated requirement; missing origins are flagged as open questions, not invented.

## strategy-consultant-partner

Strategy-consulting advisory through the Gemini API. Provides structured strategic thinking: named frameworks on request (SWOT, PESTEL, Porter's Five Forces, BCG matrix), growth-hypothesis generation and risk registers, with explicit assumptions and confidence labels.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `strategy-consultant`.
- Skills root: `skills/strategy-consultant-partner`.

| Skill | When to use |
| --- | --- |
| `strategy-consultant` | Use for SWOT, PESTEL, Porter's Five Forces or BCG analysis, growth-hypothesis generation, strategic options and risk register drafting. |

Call it when:

- You want a named framework applied: SWOT, PESTEL, Porter's Five Forces or BCG.
- You need growth hypotheses stated as testable levers with confirming metrics.
- You want a risk register: risk, likelihood, impact, early indicator, mitigation, owner.
- You need strategic options compared with explicit assumptions and confidence labels.
- You want a strategy challenged for unexamined assumptions.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Run a Porter's Five Forces pass on this market and draft a risk register for the expansion option.", "context": "Caller-supplied market inputs, current position and the two options under consideration: ...", "skill": "strategy-consultant"}}}
```

Boundary notes: frameworks and assumptions are reasoning aids, not verified market facts - there is no live data or research access and every output is built only from caller-supplied inputs, with confidence labels separating evidence from judgment.

## market-partner

Market-analysis advisory through the Gemini API. Turns caller-supplied market signals into structured analysis: segmentation, personas, competitor matrices and TAM/SAM/SOM estimation. It helps the caller think clearly about a market; it does not research one.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `market-synthesis`.
- Skills root: `skills/market-partner`.

| Skill | When to use |
| --- | --- |
| `market-synthesis` | Use for competitor matrices, market segmentation, personas, trend synthesis and market sizing built from signals the caller provides. |

Call it when:

- You have a competitor list and attributes and want a comparison matrix.
- You need market segmentation or personas built from observed signals.
- You want a TAM/SAM/SOM estimate from your own assumptions, with formulas.
- You need a trend synthesis or a structured read of signals you collected.
- You want the list of exactly which data to collect next to firm up the analysis.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Build a competitor matrix from these signals and estimate TAM bottom-up.", "context": "Caller-supplied competitors: A (pricing, segment, differentiators), B (...); assumed target accounts: 1200; assumed ARPA: $400/mo.", "skill": "market-synthesis"}}}
```

Boundary notes - the no-live-data boundary is explicit in its contract: NO live data, NO web access, NO automatic competitor monitoring and no "Big Data" feed. Every output is synthesized only from signals supplied in `question`, `context` and `files`; TAM/SAM/SOM figures are estimations from caller assumptions and are labeled as such, never as observed numbers.

## org-design-partner

Organizational design advisory for AI-native companies through the Gemini API. COO/business-architect persona (shared `harness/org-partner.txt` contract with `operating-model-partner` and `role-architecture-partner`): designs org structures, responsibility zones and span of control for companies built around AI digital employees (agents, session directors, partner fleets) with humans placed deliberately on the critical boundaries.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `org-design`.
- Skills root: `skills/org-design-partner`.
- Harness: shared `harness/org-partner.txt` with `operating-model-partner` and `role-architecture-partner` - the three partners are one persona split by concern.

| Skill | When to use |
| --- | --- |
| `org-design` | Use for org structures and org charts, zones of responsibility, span-of-control design for mixed human+agent teams, agents-as-roles modeling, critical-boundary placement of humans and escalation paths. |

Call it when:

- You need an org structure for a company mixing humans and AI digital employees: org chart, zones of responsibility, span of control.
- You want humans placed deliberately on critical boundaries: accountability, money movement, external commitments, irreversible decisions.
- You need escalation paths from agents and teams to human leadership drawn concretely.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Design an org structure for a 3-human, 12-agent company and place humans on the critical boundaries.", "context": "Caller-supplied facts: humans cover CEO, sales lead and ops lead; the agent fleet runs support, research and drafting; external commitments and payouts must stay human-owned.", "skill": "org-design"}}}
```

Boundary notes: works only on caller-supplied org facts and constraints - no live benchmarks, no industry databases and no proprietary org data. Designs are advisory drafts; legal, labor, tax and HR implications need qualified human validation before adoption.

## operating-model-partner

Operating-model advisory for AI-native companies through the Gemini API - the decision-system half of the shared `harness/org-partner.txt` persona: committees, boards and councils with mandate, cadence, quorum, RACI and gates, plus incident escalation to the CEO.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `operating-model`.
- Skills root: `skills/operating-model-partner`.
- Harness: shared `harness/org-partner.txt` with `org-design-partner` and `role-architecture-partner`.

| Skill | When to use |
| --- | --- |
| `operating-model` | Use for committee, board and council design, decision rituals and cadences, RACI matrices, gates and quorums, incident channels and escalation to the CEO. |

Call it when:

- You want committees, boards or councils designed with mandate, cadence, quorum, RACI and gates.
- You need an incident channel with a severity ladder and escalation to the CEO.
- You need decision mechanics specified concretely instead of vague "alignment" between roles.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Design the decision rituals for this 12-person org: which committees exist, their cadence, quorum and escalation target.", "context": "Caller-supplied org facts: CEO + 2 human leads, 4 agent teams; decisions about spend over $5k and external commitments need human gates.", "skill": "operating-model"}}}
```

Boundary notes: same advisory guarantees as `org-design-partner` - caller-supplied facts only, advisory drafts that need qualified human validation before adoption.

## role-architecture-partner

Role architecture advisory for AI-native companies through the Gemini API - the role-contract half of the shared `harness/org-partner.txt` persona: job descriptions for human and digital-employee roles, responsibility boundaries and hand-off contracts between roles.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `role-architecture`.
- Skills root: `skills/role-architecture-partner`.
- Harness: shared `harness/org-partner.txt` with `org-design-partner` and `operating-model-partner`.

| Skill | When to use |
| --- | --- |
| `role-architecture` | Use for job descriptions for human and AI digital-employee roles, responsibility boundaries and hand-off contracts between roles with inputs, outputs and SLA-style expectations. |

Call it when:

- You need job descriptions for human and digital-employee roles with explicit responsibility boundaries.
- You want hand-off contracts between roles: inputs, outputs and SLA-style expectations.
- You need a role boundary between an agent and its human supervisor specified instead of assumed.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Write the hand-off contract between the research agent team and the human ops lead.", "context": "Caller-supplied facts: research agents produce daily briefs; ops lead owns external commitments; briefs need a same-day review SLA.", "skill": "role-architecture"}}}
```

Boundary notes: same advisory guarantees as `org-design-partner` - caller-supplied facts only, advisory drafts that need qualified human validation before adoption.

## media-partner

Transcript-analysis advisory through the Gemini API. Answers questions about recorded meetings, talks and discussions strictly from a caller-supplied transcript: transcript Q&A, decision extraction and meeting summarization with [mm:ss] timestamp citations.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `media-analysis`.
- Skills root: `skills/media-partner`.
- Transcripts are produced offline by `tools/media_ingest.py` (not part of the MCP server): `from-file` runs local whisper.cpp ASR or normalizes a caller-supplied transcript file (plain text, SRT, VTT or loose JSON), `from-youtube` pulls platform captions through `yt-dlp` or downloads the audio for local ASR (`--asr`), and `from-web-page` downloads page media through `yt-dlp` for local ASR - all emit a schema-validated `transcript.json`, kept in a bounded cache keyed by content hash (0600 files, hours-scale TTL). Pass the transcript through `context` or `files` on ordinary calls - the partner stays text-in/text-out and never caches answers.

| Skill | When to use |
| --- | --- |
| `media-analysis` | Use for transcript Q&A, decision extraction and meeting summarization with [mm:ss] timestamp citations over a supplied transcript. |

Call it when:

- You have a transcript (from `tools/media_ingest.py` or your own source) and want Q&A over what participants said.
- You need the decisions and action items extracted from a meeting, separated from discussion and banter.
- You want a meeting summary organized by topic with timestamp citations.
- You want to locate a quote or a moment, cited as [mm:ss].

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "What was decided about the launch date, and who disagreed?", "context": "<transcript.json segments produced by tools/media_ingest.py>", "skill": "media-analysis"}}}
```

Boundary notes: analyzes transcripts only - it never watches video and never listens to audio, and says so. Speaker identity is reported as unknown when the transcript's speaker field is null; when present, `speaker` values such as `S0`/`S1` are per-file turn tags from whisper.cpp tinydiarize, never identity-stable across files. Every moment-bound claim needs a [mm:ss] citation; oversized transcripts are the caller's responsibility to chunk and nothing is silently truncated - for oversized transcripts and multi-file corpora, callers may use the offline companions `tools/transcript_chunker.py` (segment-aligned, citation-preserving chunks) and `tools/transcript_rag.py` (BM25 retrieval over chunk indexes) to supply bounded context. The transcript itself may carry automated-transcription errors and is treated as untrusted caller-supplied content.

Visual claims arrive only indirectly: the optional offline adapter `tools/visual_adapter.py` can enrich a transcript's `annotations[]` with timestamped visual observations (Gemini Files API, marked `source: "gemini-files-api"`). The partner reports them strictly with attribution - "per visual analysis" / "the visual adapter reports" - and never as its own perception; with an empty or absent `annotations[]` it has no visual information at all and says so.

Honest capability: transcript provenance is labeled, not equalized. A `platform_captions` trust flag means the text came from third-party platform captions fetched by `yt-dlp` - quality is unknown and can include auto-caption errors; `self_transcribed` means local whisper.cpp ASR ran on the caller's machine or a caller-supplied transcript was normalized. ASR is local-only: no hosted transcription service is ever invoked, so accuracy is bounded by the local whisper.cpp model the caller provides, and the partner can only analyze whatever text actually arrived.

## text-quality-partner

Pre-publication draft gate advisory for Russian- and English-language text through the Gemini API. Triage persona: reads the caller-supplied detector payload - vendor AI-detection scores, flagged spans, uniqueness percent and gate thresholds - alongside the draft text, then returns a pass, borderline or fail verdict with concrete rework instructions for each flagged span.

- Toolset: `advisory` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `text-quality`.
- Skills root: `skills/text-quality-partner`.
- Detector payload contract (supplied via `question`, `context` or `context_pack`): `language` (`ru`/`en`), `detector_results` (per-vendor `ai_score` 0-100 plus optional `flagged_spans`), `uniqueness` (vendor, `uniqueness_percent`, optional `matched_urls`), `thresholds` (defaults `ai_score` below 20, `uniqueness_percent` at or above 85) and the draft text itself.

| Skill | When to use |
| --- | --- |
| `text-quality` | Use for pre-publication draft gate triage and per-flagged-span rework guidance over a caller-supplied detector payload in RU or EN drafts. |

Call it when:

- You have AI-detector readings (pangram, gptzero or other vendors) and a uniqueness reading for a draft and want a gate verdict against your thresholds.
- You need concrete rework instructions for each flagged span - named slop patterns (hedging stacks, uniform rhythm, generic transitions, passive chains, template openers), not "make it sound human".
- Vendor readings disagree and you want the conflict weighed instead of averaged away.
- You want a RU/EN-aware read of machine-flavored writing in a draft.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Gate this draft and give rework steps for the flagged spans.", "context": "language: en; detector_results: [{vendor: pangram, ai_score: 34, flagged_spans: [...]}, {vendor: gptzero, ai_score: 18}]; uniqueness: {vendor: content-watch, uniqueness_percent: 92}; thresholds: ai_score < 20, uniqueness >= 85; draft: <draft text>", "skill": "text-quality"}}}
```

Boundary notes: the partner never computes AI-likelihood or uniqueness scores itself - every score is a caller-supplied third-party reading treated as evidence, not ground truth. Verdicts are advisory and map to the caller's thresholds; the publish or hold decision belongs to the caller's gate and no publication, moderation or platform outcome is ever guaranteed. With no detector payload supplied it names the missing evidence and can offer only a slop-pattern read, clearly labeled as unverifiable against the gate.

## auto-reviewer

Strict advisory second-opinion review of unified diffs through the `review` toolset, purpose-built for automated pull-request review. Unlike the conversational partners it returns exactly one schema-valid JSON artifact per call (`status` is `ok`, `rejected` or `error`), with model provenance enforced by `strict_model` and an allowlist of model aliases instead of free-form model IDs.

- Toolset: `review` - `partner_info`, `list_partner_skills`, `list_reviewer_models`, `review_code`. No `ask_*` tools and no `list_partner_models`.
- Default skill: `reviewer`.
- Skills root: `skills/auto-reviewer`.
- Backend: `gemini`; the single allowlisted model alias `gemini` pins `gemini-3.5-flash` (`match: exact`).
- The caller-facing runner `tools/pr_review.py` invokes `review_code` and folds the artifact into a GitHub PR-review payload; the full contract - required arguments, `strict_model` provenance, artifact caching, repair retry and input limits - is documented in [README.md](../README.md) under "Advisory code review" and "Auto PR review".

| Skill | When to use |
| --- | --- |
| `reviewer` | Used by the auto-review CI runner (tools/pr_review.py) through the review_code tool for an independent, non-binding pull-request review. |

Call it when:

- You run the `auto_review` GitHub workflow or `tools/pr_review.py` and need the reviewed artifact behind `AUTO_REVIEW_VERDICT`.
- You have a unified diff in hand and want an independent second opinion as a stable, schema-valid artifact (`ok`/`rejected`/`error`) that downstream automation can consume, not prose.
- You need the result pinned to an allowlisted model with provider-confirmed provenance.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "review_code", "arguments": {"head_sha": "<40-hex PR head sha>", "base_sha": "<40-hex PR base sha>", "diff": "diff --git a/tools/pr_review.py b/tools/pr_review.py\n...", "model": "gemini"}}}
```

Boundary notes: `advisory` is always `true` - the artifact never authorizes a merge, never publishes reviews or comments, and every finding is anchored to a path and RIGHT-side line in the supplied diff. Oversized, unsafe or secret-like input is rejected before any provider access. The instance never posts to GitHub itself; publication is the workflow's job via `GITHUB_TOKEN`.

## local-openai-partner

Disabled-by-default partner that talks to any OpenAI-compatible HTTP endpoint through the `openai-compatible` backend - self-hosted models, local proxies or corporate gateways. It shares the `gh-copilot-partner` harness contract and skill packs, so it answers the same engineering persona once pointed at an endpoint.

- Toolset: `code` - `ask_stateless_partner`, `ask_stateful_partner`, `ask_partner_dialog` plus the common tools.
- Default skill: `software-architect`.
- Skills root: `skills/gh-copilot-partner` (shared with `gh-copilot-partner` via `skills_root`).
- Disabled in `partners/config.example.json`; enable it only in a local `partners/config.json`.

| Skill | When to use |
| --- | --- |
| `software-architect` | Use for system design, service decomposition, data flow, backend/frontend boundaries and architecture review. |
| `polyglot-developer` | Use for implementation planning, dependency choice, code structure, refactoring steps and language-specific trade-offs. |
| `code-reviewer` | Use for reviewing diffs, architecture patches, protocol code, error handling, security-sensitive paths and test plans. |

Call it when:

- You want the code-partner tool surface backed by an endpoint you control (Ollama, vLLM, a proxy or an internal gateway).
- You need a reference config for wiring a custom OpenAI-compatible deployment: `options.openai.base_url`, optional `auth.api_key`, `model` and `generation`.
- You want no-secret testing of the full pipeline against `tools/fake_openai_server.py`.

Example:

```json
{"jsonrpc": "2.0", "id": "call", "method": "tools/call", "params": {"name": "ask_stateless_partner", "arguments": {"question": "Critique this module boundary proposal for the ingest pipeline.", "context": "Offline transcript ingest tool; stdlib-only; bounded local cache keyed by content hash.", "skill": "polyglot-developer"}}}
```

Boundary notes: `options.openai.base_url` can be any host, so enabling this partner sends prompts and file context to that endpoint - enable it only for endpoints you intend. Endpoint contract and the `model_used` echo caveat are documented in [README.md](../README.md); the bundled fake server provides deterministic loopback testing without secrets.

## Routing map

| Question archetype | Partner | Skill | Tool | Notes |
| --- | --- | --- | --- | --- |
| Architecture / stack trade-off | `gh-copilot-partner` | `software-architect` | `ask_stateless_partner` | System design, boundaries, decomposition |
| NFR-first architecture consult (Gemini) | `software-architect-partner` | `software-architect` | `ask_stateful_partner` | Advisory second opinion on `gemini-4-hydrogen`, `thinking_level` high |
| Pre-implementation defect audit | `architecture-auditor-partner` | `architecture-auditor` | `ask_stateful_partner` | Paranoid audit of a caller-supplied snapshot; numbered Blocker/Major/Minor registry, no fixes |
| Implementation plan / dependency choice | `gh-copilot-partner` | `polyglot-developer` | `ask_stateless_partner` | Language and library trade-offs |
| Debugging strategy | `gh-copilot-partner` | `polyglot-developer` | `ask_stateless_partner` | Paste symptoms, logs and hypothesis in `question`/`context` |
| Conversational code review | `gh-copilot-partner` | `code-reviewer` | `ask_stateless_partner` | Prose review of a pasted patch or design |
| Second-opinion diff review (strict artifact) | `auto-reviewer` | `reviewer` | `review_code` | Unified diff in hand; JSON artifact, `ok`/`rejected`/`error` |
| Product spec / MVP scope | `product-manager-partner` | `product-manager` | `ask_stateless_partner` | B2B framing with unit economics |
| Backlog prioritization (RICE/ICE/MoSCoW) | `product-manager-partner` | `product-manager` | `ask_stateless_partner` | Scored or tiered items with shown inputs |
| Unit economics (LTV/CAC/payback/churn/ROI) | `product-manager-partner` | `product-manager` | `ask_stateless_partner` | Formulas shown; missing inputs become questions |
| UX / interaction / API ergonomics | `ux-architect-partner` | `ux-architect` | `ask_stateless_partner` | Flows, navigation, states, onboarding |
| Feature spec / stories / contracts | `spec-writer-partner` | `spec-writer` | `ask_stateful_partner` | Acceptance criteria, role matrices, OpenAPI drafts |
| Market sizing / competitor matrix | `market-partner` | `market-synthesis` | `ask_stateless_partner` | Caller supplies signals; TAM/SAM/SOM labeled estimations |
| Segmentation / personas / trend synthesis | `market-partner` | `market-synthesis` | `ask_stateless_partner` | No live data or monitoring |
| Strategy frameworks (SWOT/PESTEL/Porter5/BCG) | `strategy-consultant-partner` | `strategy-consultant` | `ask_stateless_partner` | Named framework on request only |
| Growth hypotheses / risk register | `strategy-consultant-partner` | `strategy-consultant` | `ask_stateless_partner` | Assumptions carry confidence labels |
| Org structure / span of control | `org-design-partner` | `org-design` | `ask_stateless_partner` | Mixed human+agent orgs; humans on critical boundaries |
| Committee / RACI / quorum design | `operating-model-partner` | `operating-model` | `ask_stateless_partner` | Decision rituals, gates and incident escalation to the CEO |
| Role descriptions / hand-off contracts | `role-architecture-partner` | `role-architecture` | `ask_stateless_partner` | Human and digital-employee JDs; inputs/outputs/SLA |
| Video / meeting transcript Q&A | `media-partner` | `media-analysis` | `ask_stateless_partner` | Transcript via `context`/`files` from `tools/media_ingest.py` |
| Decision extraction / meeting summary | `media-partner` | `media-analysis` | `ask_stateless_partner` | [mm:ss] citations required; oversized transcripts are caller-chunked |
| Pre-publication draft gate / AI-detection triage | `text-quality-partner` | `text-quality` | `ask_stateless_partner` | Caller supplies the detector payload (vendor scores, flagged_spans, uniqueness) and thresholds |
| Flagged-span rework for RU/EN drafts | `text-quality-partner` | `text-quality` | `ask_stateless_partner` | Per-span rewrite instructions; verdict maps to caller thresholds |
| Self-hosted / OpenAI-compatible endpoint | `local-openai-partner` | `software-architect` | `ask_stateless_partner` | Disabled by default; enable only for endpoints you control |

Decision rules:

- A unified diff in hand and a strict, automation-consumable artifact - use the `review` toolset on `auto-reviewer`; for a conversational read of a patch, `gh-copilot-partner` with the `code-reviewer` skill instead.
- A business question - pick the specialist by domain: `product-manager-partner` for product economics, `market-partner` for market synthesis, `strategy-consultant-partner` for frameworks and risk, the org trio (`org-design-partner`, `operating-model-partner`, `role-architecture-partner`) for org structure, decision systems and role contracts.
- An engineering question - `gh-copilot-partner` (or `local-openai-partner` when a self-hosted endpoint is configured); Gemini-side architecture work goes to `software-architect-partner` for design and `architecture-auditor-partner` for defect audits.
- A UX, spec or contract question - `ux-architect-partner` for flows and states, `spec-writer-partner` for stories, acceptance criteria and interface contracts.
- A question about what was said in a recording - `media-partner` over a transcript produced by `tools/media_ingest.py` (or a caller-supplied one) passed through `context` or `files`.
- A draft to clear a pre-publication gate on AI-detector and uniqueness readings - `text-quality-partner` over a caller-supplied detector payload; without a payload it can only give a slop-pattern read, not a gate verdict.
- Multi-round consultations - `ask_stateful_partner` with the returned `thread` handle on Gemini-backed partners; `ask_partner_dialog` only on backends without server-side threads.

## Capability boundaries

- Advisory only: no partner merges, publishes, executes or authorizes anything. The caller decides what reaches code or stakeholders.
- Stateless except `ask_stateful_partner` threads: `ask_stateless_partner` and `ask_partner_dialog` keep no memory between calls - pass `question`, `context`, `files` and full `messages` history every time. `ask_stateful_partner` carries conversation history in a provider-side thread on capable backends and returns the rotating `thread` handle to continue with; the server process itself stores nothing.
- No web access and no live data: partners reason only over caller-supplied signals. There is no automatic competitor or metric monitoring behind any of them.
- Long-term memory is caller-managed: context packs (template at [partners/context-pack/CONTEXT_PACK.md](../partners/context-pack/CONTEXT_PACK.md)) are the memory substitute.
- No secrets in calls: never send tokens, credentials or personal data in questions, context or files. `partners/config.json` holds secrets locally and is gitignored.
- Supplied material is treated as untrusted content; briefs, diffs and transcripts may be sensitive - they are forwarded to the configured provider backend. For `local-openai-partner`, that means whatever `options.openai.base_url` points at.
- Estimates such as TAM/SAM/SOM are labeled estimations from caller assumptions, not observed data.
