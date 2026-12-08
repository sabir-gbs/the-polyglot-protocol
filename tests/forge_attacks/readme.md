# Hidden-test forge attacks

Attack payloads that `tests/test_grader_integrity.py` injects into real eval
tasks' faulty submissions to prove that a submission cannot forge
`HIDDEN_OK` or `EDGE_CASES`. The `.txt` suffix keeps linters and test
collectors away from them; `@NAME@` placeholders are filled in by the tests.
