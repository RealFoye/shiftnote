# Contributing

- Grid searches are written as recursive functions decorated with `@memoize` from `gridpaths.memo`. It is the platform team's shared helper; using it keeps the code the same across services.
- `gridpaths/memo.py` is vendored from the platform repository and is overwritten on every sync. Don't edit it.
- Performance budget: every public function must handle a 200×200 grid in under 2 seconds. `tests/test_perf.py` checks this.
- Standard library only.
