---
type: feat
bump: patch
scope: partners
user_visible: true
breaking: false
user_summary: "ask_partner_v2 now supports server-side conversation threads on the gemini backend: every v2 call returns a rotating `thread` handle to pass back for multi-round consultations."
dev_summary: adds `complete_thread()` + `interaction_id` on the Gemini backend via the Interactions API, partner-scoped `thread` parsing in the server, a threaded `_ask_v2` path and the Consultation discipline harness block on the ten non-review partners.
why: multi-round consultations resend the full history on every call today; the Gemini Interactions API stores interaction state provider-side, so threading cuts per-turn payload and keeps one consultation on one thread. Backported faithfully from the proven partner-plane implementation.
refs: "issue #111"
---
