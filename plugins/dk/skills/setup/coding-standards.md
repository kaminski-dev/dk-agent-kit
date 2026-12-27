# Writing CODING_STANDARDS.md

`CODING_STANDARDS.md` is read by the Standards reviewer in `dk:code-review`, not by the implementer up front. It holds judgement calls only: conventions a reviewer can apply to a diff that no linter could ever check (the shape new query code takes, where writes go, how a dialog is built, which error type a handler returns).

Shape: one `##` heading per area (Go, TypeScript, UI, tests), a bullet per rule, each rule stating the expected shape and, when it isn't obvious, the reason or the ADR behind it.
