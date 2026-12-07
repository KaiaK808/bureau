section: Fixed

- Preserve trusted shell askpass authentication through private Git publication by pinning absolute helper paths and SSH askpass requirements, rejecting agent-writable helpers before launch, and overriding repository `core.askPass`. Validation: focused offline transport and credential tests; authenticated network publication and the full suite remain unverified.

  **Upgrade:** resync the scripts scope and restart drivers; no configuration change.
