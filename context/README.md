# Auto-Torrent Agent Context

This folder is the handoff and memory package for future AI agents/operators.

## Mandatory first step

Before changing code, running workflows, or interpreting runtime state, read:

1. [`AI_HANDOFF.md`](AI_HANDOFF.md) — canonical current context and continuation rules.
2. [`CURRENT_STATE.md`](CURRENT_STATE.md) — current repository/runtime state.
3. [`HISTORY.md`](HISTORY.md) — chronological work history.
4. [`TEST_RESULTS.md`](TEST_RESULTS.md) — observed test evidence.
5. [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) — unresolved issues and cautions.

The canonical memory file is:

```text
context/AI_HANDOFF.md
```

Future agents must update that file and the relevant modular file after meaningful
work. Never record API keys, passwords, tokens, or secret file contents here.

## Operating rules

- Do not run destructive TorBox actions without explicit operator authorization.
- Prefer dashboard workflows; do not invent hidden commands.
- Treat `database/`, `cache/`, and `auth/` as runtime/private state.
- Do not reset, discard, or overwrite user state without confirmation.
- Run tests before committing.
- Record commit hashes, commands, outcomes, and remaining risks.
