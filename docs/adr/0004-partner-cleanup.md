# ADR-0004: Partner roster cleanup - market/media renames, auto-reviewer and local-openai-partner removal

- Status: accepted
- Date: 2026-12-26
- Refs: issue #117, supersedes the shipping parts of ADR-0002

## Context

Two naming inconsistencies and two dead roster entries accumulated
since the ADR-0003 restructure:

- `market-partner` carried an org-domain advisory role but its id did
  not follow the `*-partner` domain naming used by the rest of the
  advisory roster.
- `media-partner` had the same problem - the id did not name what the
  partner analyzes.
- `auto-reviewer` existed only to feed the `auto_review` GitHub
  workflow through `tools/pr_review.py`. The automated PR-review path
  is being retired, leaving a Gemini review instance, a dedicated
  skill pack and a CI workflow whose only purpose was that pipeline.
- `local-openai-partner` was shipped disabled and never enabled in
  practice; it existed mainly as a reference config for the
  `openai-compatible` backend, which stays in the codebase regardless.

## Decision

Clean the roster so every configured partner id names its domain and
no dead instances ship in `partners/config.example.json`:

- Rename `market-partner` to `org-market-partner`: config key,
  `skills/market-partner/` moves to `skills/org-market-partner/` and
  `harness/market-partner.txt` moves to
  `harness/org-market-partner.txt`. The skill name `market-synthesis`
  is unchanged.
- Rename `media-partner` to `media-analysis-partner` with the same
  treatment (`skills/media-analysis-partner/`,
  `harness/media-analysis-partner.txt`). The skill name
  `media-analysis` is unchanged.
- Remove `auto-reviewer` entirely: the config entry,
  `skills/auto-reviewer/`, `harness/auto-reviewer.txt`,
  `.github/workflows/auto_review.yml`, `tools/pr_review.py` and the
  `review-protocol-smoke` job in `.github/workflows/smoke.yml`. The
  `review` toolset machinery (`partners/review/`, the `review_code`
  and `list_reviewer_models` code paths in `partners/core/server.py`)
  stays: tests exercise it through synthetic configs and a locally
  configured `toolset: "review"` partner still gets the full surface.
- Remove the `local-openai-partner` entry from
  `partners/config.example.json`. The `openai-compatible` backend
  adapter stays in `partners/backends/` and keeps its
  `openai-compat-smoke` CI coverage (the job generates its own
  one-partner config per run), documented as an unconfigured backend.

`PARTNER_VERSION` bumps 0.3.1 to 0.4.0: the configured partner roster
is part of the server surface and this is a breaking change for
client registrations.

## Consequences

- Client registrations and local `partners/config.json` files that
  use the old partner ids (`market-partner`, `media-partner`,
  `auto-reviewer`, `local-openai-partner`) must be updated; the old
  ids now fail as unconfigured partners.
- PRs no longer get an automated `AUTO_REVIEW_VERDICT` comment; code
  review is conversational via `gh-copilot-partner` (`code-reviewer`
  skill) or a locally configured `review`-toolset partner.
- `review_code` keeps its always-artifact contract, but there is no
  shipped review partner, no `reviewer` skill pack and no CI consumer.
- The `openai-compatible` backend remains exercised by
  `openai-compat-smoke` (generated CI config) and unit tests, so the
  backend itself does not rot.

## Alternatives considered

- Keep `auto-reviewer` configured but unused: rejected - a configured
  partner that nothing calls still costs secret handling, docs and
  test surface, and its only consumer is gone.
- Delete the `review` toolset code too: rejected - the machinery is
  still covered by tests and stays useful to local configs; removing
  it is a separate decision.
- Keep `local-openai-partner` as a disabled reference: rejected - a
  documented backend plus a two-line config example covers the same
  need without a dead roster entry; the generated config in
  `openai-compat-smoke` is the live reference.
- Rename `market-partner`/`media-partner` to `market-analysis-partner`
  / `media-partner-v2` or similar: rejected - `org-market-partner`
  groups it with the org-domain advisory family and
  `media-analysis-partner` names the existing `media-analysis` skill.
