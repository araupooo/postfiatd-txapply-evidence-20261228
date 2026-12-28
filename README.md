# postfiatd transaction application pipeline

Technical analysis of `apply`, `preflight`/`preclaim`/`doApply`,
`TxConsequences`, and fee claiming at pinned upstream commit
`0085a1ff885d6a446369cf73a4430f75af22be55`, with a synthetic standard-library
harness (it does not execute postfiatd).

Run:

```bash
python3 evidence/2026-12-27-txapply/harness/model.py
bash evidence/2026-12-27-txapply/scripts/verify-upstream-pin.sh /path/to/upstream
cd evidence/2026-12-27-txapply && sha256sum -c MANIFEST.sha256
```

See `evidence/2026-12-27-txapply/REPORT.md` and `ci-evidence.md`.
