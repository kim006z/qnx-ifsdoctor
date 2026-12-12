# Use ifsdoctor as a pre-commit hook

A boot cycle on real hardware is minutes; a commit is instant. Put the review in
front of the commit so the buildfile never leaves your machine broken.

`.pre-commit-config.yaml` in your board repository:

```yaml
repos:
  - repo: https://github.com/kim006z/qnx-ifsdoctor
    rev: v0.4.0
    hooks:
      - id: ifsdoctor
        # optional: resolve `dest = src` sources for sizes and missing-file checks
        args: ["--root", "images/root"]
```

Then:

```bash
pre-commit install
pre-commit run ifsdoctor --all-files
```

The hook runs once per staged `*.build`. It exits non-zero on warnings as well as
errors, so a duplicate entry or a mount without `waitfor` blocks the commit the
same way a syntax error does. If a finding is intentional, the file-level
`--no-script-check` / `--no-boot-check` flags (or `# ifsdoctor: ignore` in a
wrapper script) are the escape hatch — but it is worth reading the rule first:
every rule in this repository exists because it has already cost somebody a boot.
