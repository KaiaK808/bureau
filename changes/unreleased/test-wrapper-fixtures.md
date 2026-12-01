section: Fixed

- Repair wrapper-routing test fixtures by sharing production shell helpers and runtime copies, pinning handle filtering, and restoring reachable clock and mutation controls. **Upgrade:** no adopter action or runtime change. Validation: static checks and focused offline probes only; the full suite must run on a separate host, and conflict controls still depend on the pending runtime base-resolution fix.
