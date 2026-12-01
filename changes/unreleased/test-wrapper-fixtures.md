section: Fixed

- Repair wrapper-routing test fixtures by sharing production shell helpers and runtime copies, pinning handle filtering, and restoring reachable clock and mutation controls. **Upgrade:** no adopter action or runtime change for these fixture repairs. Validation: static checks and focused offline probes only; the runtime base-resolution fix is now included alongside these fixtures, and the full suite and conflict control baselines still require validation on a separate host.
