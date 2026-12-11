# Benchmarks: known-answer tests

Every expected value in `test_known_answers.py` is derived **by hand** in the comment
above the assertion, independently of the code under test. They answer "does the
platform compute the right thing?", not just "does it run?", and are the basis of the
validation section in `docs/paper/`.

Run: `uv run pytest tests/benchmarks -v`

Tests that wrap an external program (MAFFT, …) check *invariants* that hold for any
version (e.g. an alignment never changes the residues) and are skipped when the
program is not installed.

To add a benchmark: build a tiny input, work out the answer on paper, put the
derivation in a comment, assert it.
