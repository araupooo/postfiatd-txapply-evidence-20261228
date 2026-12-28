# CI evidence

Workflows:

- `.github/workflows/ci.yml` — runs the synthetic harness, diffs its output
  byte-for-byte against `logs/harness.log`, verifies `MANIFEST.sha256`, and
  runs the pin script with `bash` (upstream absent in CI, so it reports the
  pinned commit and skips hash checks).
- `.github/workflows/tamper-abort.yml` — copies the evidence directory,
  tampers with `REPORT.md`, and requires `sha256sum -c MANIFEST.sha256` to
  fail (exit 1).

Local reproduction is recorded in
`evidence/2026-12-27-txapply/clean-clone-transcript.txt`, including the
pin check against the read-only pinned checkout (PIN PASS), byte-identical
harness output, manifest verification (7 OK), and tamper detection (exit 1).
