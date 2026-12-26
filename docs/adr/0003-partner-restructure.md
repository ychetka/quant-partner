# ADR-0003: Partner roster restructure and canonical ask-tool names

- Status: accepted
- Date: 2026-11-27
- Refs: issue #115

## Context

The partner roster had grown organically and carried several problems:

- `gemini-product` was a multi-skill grab-bag (six packs, a bespoke
  `product` toolset and three `ask_product_partner*` alias tools) that
  overlapped the dedicated advisory partners in scope.
- The `org-partner` single instance mixed three distinct concerns -
  org structure, operating model and role contracts - behind one
  default skill, so routing could not tell them apart.
- `architect-partner` was audit-only while `gh-copilot-partner` held the
  general architecture persona; `pm-partner`, `strategy-partner`,
  `comms-partner` and `code-reviewer` duplicated capabilities better
  expressed as focused partners.
- The tool surface accumulated legacy aliases (`ask_code_partner*`,
  `ask_product_partner*`) on top of `ask_partner`/`ask_partner_v2`, and
  the `_v2` name told callers nothing about the actual contract
  difference: server-side conversation threads.

## Decision

Restructure the roster around the `advisory` toolset with exactly one
skill pack per partner, all on the `gemini` backend with
`models.default` `gemini-4-hydrogen`, fallbacks `gemini-4-neon` and
`gemini-4-argon`, `thinking_level: "high"` and `max_continuations: 8`:

- Renames: `architect-partner` > `software-architect-partner` plus a
  new `architecture-auditor-partner` (the audit persona kept separate);
  `pm-partner` > `product-manager-partner`; `strategy-partner` >
  `strategy-consultant-partner`.
- New backported partners: `ux-architect-partner`, `spec-writer-partner`.
- Split: `org-partner` > `org-design-partner`,
  `operating-model-partner`, `role-architecture-partner`, all sharing
  `harness/org-partner.txt`.
- Kept as-is: `market-partner`, `media-partner`,
  `text-quality-partner`, `auto-reviewer`, `gh-copilot-partner` and
  `local-openai-partner` (the last two keep their multi-pack shared
  `skills/gh-copilot-partner` root).
- Removed: `gemini-product`, `pm-partner`, `comms-partner`,
  `architect-partner` and the `code-reviewer` partner instance
  (`auto-reviewer` remains the only `review` toolset).

Rename the ask tools to state the contract explicitly:
`ask_partner` > `ask_stateless_partner`, `ask_partner_v2` >
`ask_stateful_partner` (same `thread` handle contract). The
`_legacy_ask_prefix` / `_canonical_ask_name` alias mechanism is
deleted outright - the retired names fail as unknown tools rather than
silently dispatching. `ask_partner_dialog` keeps its name, gains a
`DEPRECATED:` description prefix, and remains only for backends
without server-side threads (`copilot-direct`, `openai-compatible`).

The `product` toolset disappears with `gemini-product`; any non-review,
non-advisory `toolset` value now routes to the same generic ask
surface.

## Consequences

- Every configured partner has one obvious skill and one obvious
  purpose; routing docs can map question archetypes to partner ids
  without ambiguity.
- Consumers must update tool names (`ask_partner`, `ask_partner_v2`,
  `ask_code_partner*`, `ask_product_partner*` are gone) and partner ids
  (`pm-partner`, `strategy-partner`, `org-partner`,
  `architect-partner`, `comms-partner`, `code-reviewer`) in client
  registrations and local `partners/config.json` files.
- Callers wanting conversation continuity migrate from
  `ask_partner_dialog` to `ask_stateful_partner` on Gemini-backed
  partners; the dialog tool still works on `gh-copilot-partner` and
  `local-openai-partner`.
- The three org partners share one harness file, so persona changes
  land once - but a per-partner harness tweak is no longer possible
  without splitting the file.

## Alternatives considered

- Keep `gemini-product` as the multi-skill Gemini hub: rejected - it
  blurred partner boundaries, needed its own toolset branch and
  duplicated skills that now live one-per-partner.
- Keep `org-partner` as one instance with three skills: rejected - the
  default-skill contract made two of the three capabilities invisible
  unless the caller knew the pack names; three partners route cleanly.
- Keep the retired tool names as aliases with deprecation warnings:
  rejected - the alias mechanism was exactly the complexity being
  removed; unknown-tool failure is louder and safer for a public
  contract.
- Rename `ask_partner_dialog` too: rejected - it is kept working for
  `copilot-direct`/`openai-compatible` and marked DEPRECATED instead of
  breaking those backends' only multi-turn surface.
