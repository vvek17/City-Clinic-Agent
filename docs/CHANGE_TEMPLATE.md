# How to record a change

Copy the block below into [CHANGELOG.md](../CHANGELOG.md) under **Unreleased**, above the previous entry. Use one entry per change, even when several files changed together.

```markdown
### YYYY-MM-DD — Short description of what changed

- **Change** What can the user or developer do differently now?
- **Why** What problem did this solve?
- **Files** Which files changed and what does each one do?
- **Checks** Which commands ran? Give the actual results, including skips or failures.
- **Still open** What remains untested or needs a decision?
```

For AI changes, distinguish offline tests from live calls. Record the model, dataset and before/after scores when available. If a check was skipped, say why. Keep keys, personal details and raw caller messages out of the log.
