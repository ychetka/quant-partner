---
type: refactor
bump: minor
scope: partners
user_visible: true
breaking: true
user_summary: renamed `market-partner` to `org-market-partner` and `media-partner` to `media-analysis-partner`, removed the `auto-reviewer` partner together with the auto-PR-review CI workflow, and dropped the disabled `local-openai-partner` entry (the `openai-compatible` backend stays, unconfigured).
dev_summary: renames two partner ids with their skills roots and harness files, deletes the auto-reviewer instance plus tools/pr_review.py and auto_review.yml, removes the local-openai-partner config entry and the review-protocol-smoke CI job, and bumps PARTNER_VERSION to 0.4.0.
why: the roster carried stale names and two dead entries whose only consumers (the auto-review workflow and a disabled reference config) no longer justify a configured partner; review toolset machinery and the openai-compatible backend remain available to local configs.
refs: "issue #117, ADR-0004"
---

## Spec impact

- `market-partner` is now `org-market-partner`; `media-partner` is now
  `media-analysis-partner`. Skill names (`market-synthesis`,
  `media-analysis`) are unchanged - only partner ids, `skills_root`
  paths and harness file names move.
- `auto-reviewer` is gone: config entry, `skills/auto-reviewer/`,
  `harness/auto-reviewer.txt`, `.github/workflows/auto_review.yml`,
  `tools/pr_review.py` and the `review-protocol-smoke` CI job. No
  `review`-toolset partner ships in `config.example.json`; the
  `review_code`/`list_reviewer_models` code paths remain for locally
  configured partners.
- `local-openai-partner` is gone from `config.example.json`. The
  `openai-compatible` backend still ships and is covered by the
  `openai-compat-smoke` CI job, which generates its own partner
  config.
- Local `partners/config.json` files and MCP client registrations
  using the old partner ids must be updated; old ids fail as
  unconfigured partners.
