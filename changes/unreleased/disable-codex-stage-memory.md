section: Fixed

- Bureau disables memory use and generation for every background Codex stage, including independent reviews. Interactive preferences stay unchanged. The CLI must accept `--disable memories`, `-c memories.generate_memories=false` and `-c memories.use_memories=false` together.
  **Upgrade** the skill source, pause dispatch and compare installed scripts with the templates. Preview and resync the complete scripts scope with `--resync-scripts`, preserve reviewed customizations and restart drivers. `--update` changes configuration only. No configuration or profile edit is needed.
  The operator reported memory enabled in their Codex home on Codex CLI 0.177.4, where an empty home lists it as off, and confirmed the feature switch. Offline tests verify the arguments sent to each child. A live run on Codex CLI 0.177.4 accepted the combined options. Actual memory access and other CLI versions remain unverified.
