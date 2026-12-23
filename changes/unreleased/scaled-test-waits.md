section: Fixed

- The test runner scales three waits for slow CI workers and reports the original and scaled limits on timeout. The dispatcher refill check now uses a fixed bound well below the idle poll interval. **Upgrade:** No resync is needed. Direct test runs keep their original limits when `BUREAU_TEST_WAIT_SCALE` is unset. Validation: Focused tests cover deadline overrides and timeout diagnostics. Hosted macOS timings remain unverified.
