# Bureau Constitution

## Core Principles

1. Keep each pull request focused on one change. Describe the behavior and how reviewers can verify it.
2. Run `bash tests/run.sh` before requesting review and report the results. Use local fixtures for providers and network services.
3. Give every new guard test a negative control that demonstrates the failure it catches. Name the control in the pull request.
4. Keep secrets and internal references out of published files. Use synthetic examples, run `bash tests/test_no_internal_refs.sh` and report vulnerabilities privately as described in `SECURITY.md`.
5. Update documentation with the code in the same pull request. For changes that affect adopters, include an unreleased changelog fragment with upgrade steps and validation limits.

## Governance

Review changes against `CONTRIBUTING.md`, the runtime invariants in `AGENTS.md` and the security policy in `SECURITY.md`. Update this constitution when those rules change.
