---
type: refactor
bump: minor
scope: partners
user_visible: true
breaking: true
user_summary: "Partner roster restructured: `ask_partner`/`ask_partner_v2` are now `ask_stateless_partner`/`ask_stateful_partner`, `ask_partner_dialog` is deprecated, partner ids were renamed/split/removed (new: `software-architect-partner`, `architecture-auditor-partner`, `product-manager-partner`, `ux-architect-partner`, `spec-writer-partner`, `strategy-consultant-partner`, `org-design-partner`, `operating-model-partner`, `role-architecture-partner`); update client registrations and tool calls."
dev_summary: removes the legacy-alias dispatch layer and the `product` toolset, converges every advisory partner on gemini `gemini-4-hydrogen` + `gemini-4-neon`/`gemini-4-argon` fallbacks with `thinking_level` high and `max_continuations` 8, gives each partner exactly one skill pack under its own `skills/<partner>/` root, and splits `org-partner` into three partners sharing `harness/org-partner.txt`.
why: the roster had overlapping multi-skill partners (gemini-product, org-partner) and cryptic tool names (`_v2` hid the stateful-thread contract); one-partner-one-skill plus self-describing tool names make routing and the contract explicit.
refs: "issue #115, docs/adr/0003-partner-restructure.md"
---

## Spec impact

- Tool renames: `ask_partner` > `ask_stateless_partner`,
  `ask_partner_v2` > `ask_stateful_partner` (same `thread` handle
  contract); `ask_partner_dialog` keeps its name with a `DEPRECATED:`
  description, for backends without server-side threads only.
- Retired names (`ask_partner`, `ask_partner_v2`, `ask_code_partner*`,
  `ask_product_partner*`) fail as unknown tools - the legacy alias
  mechanism is removed, not deprecated.
- Removed partners: `architect-partner`, `gemini-product`,
  `pm-partner`, `comms-partner`, `code-reviewer` (the `auto-reviewer`
  review instance stays).
- Local `partners/config.json` files must be migrated by hand to the
  new partner ids; `partners/config.example.json` shows the new
  roster.
