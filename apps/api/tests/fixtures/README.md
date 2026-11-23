# Test fixtures

`content/` is a frozen copy of the repository's `content/` at commit a644c43 (before the owner's
Gĩkũyũ trust audit). Tests about the loader, trust rules, lessons and reviews run against it, so
they don't change every time a reviewer decides something in the real `content/`. It is test data
only: never served, never exported to. Real strings, copied, not invented. In this copy, Gĩkũyũ is
still signed by "owner" on purpose (the revoke tests need verified Gĩkũyũ to withdraw).

`tests/test_content_load.py::test_live_content_loads` keeps the real `content/` honest.
