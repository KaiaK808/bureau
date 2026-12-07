section: Added

- Acceptance briefs now show an explicit failing-check total and per-check CI-caused, code-caused or unknown evidence, with separate cancelled and expired queued checks. The merge gate retains its stricter conclusion policy. **Upgrade:** resync the scripts scope; no configuration change. Existing frozen briefs keep their bodies. Validation: focused fake check-run/jobs fixtures cover conclusions, step attribution, negative controls and deadline exhaustion; live Actions qualification and the full runtime suite remain outstanding.
