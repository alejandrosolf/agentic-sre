# Development skills (Claude Code)

Skills used by Claude Code while developing this repo. They are **not** part of the SRE agent; the
agent's own diagnostic skills live in `skills/` at the repo root.

| Skill | Use | Upstream |
|---|---|---|
| `ponytail` | Writing code: smallest complete change, good patterns, no speculative code | `skills/ponytail/SKILL.md` |
| `ponytail-review` | Reviewing each branch before opening or updating a PR (findings only) | `skills/ponytail-review/SKILL.md` |

- Source: https://github.com/DietrichGebert/ponytail, vendored unmodified at commit
  `542ac6b59d2a178360218b27d3a4cd438fcea19e` (2026-12-12).
- License: MIT, see [LICENSE-ponytail](LICENSE-ponytail).
- Vendored instead of installed as a plugin so the instructions cannot change silently. To update,
  copy the new files, review the diff, and update the commit above.
