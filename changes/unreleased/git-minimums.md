section: Documentation

- Clarify that the shared runtime requires Git 2.26+ and the test suite requires
  Git 2.28+ because its fixtures use `git init -b` to create temporary repositories
  on `main`. If you use an older Git, upgrade to Git 2.28 or later before running
  the suite. This clarification requires no runtime upgrade or asset resync.
  Validation covers the documentation, generated manual and changelog.
  Execution on Git 2.26 remains unverified.
