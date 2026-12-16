# Advanced research profiles

The default application profile is synthetic local development. `--profile research` starts only the
isolated sensitive SeaweedFS scaffold in addition to core services. It does **not** make the system
ready to collect human voice or other participant data.

## Current enforced boundary

- `seaweedfs-sensitive` has no `ports` entry.
- It is attached only to the Docker `sensitive-internal` network.
- It uses credentials distinct from the ordinary store.
- The ordinary API is not attached to the sensitive network and receives no sensitive credentials.
- `.secrets/sensitive_*` files are mounted only into the sensitive store in this scaffold.

## Missing release gates

Before any participant data, implement and pass the master specification's consent-gated research
API, intent-aware upload gateway, credential-owning fenced broker, one-use administrator journal,
withdrawal receipt/register and retention jobs, aggregate/model freeze, frozen backup, restore, and
full-environment handoff. Obtain ethics and named-custodian approvals first. These are mandatory
controls, not future polish.

For infrastructure-only boundary testing after those approvals:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 -WithResearchStorage
```

The script prints a warning. Do not publish a sensitive S3 port for convenience and do not attach the
ordinary API or OpenAI egress worker to `sensitive-internal`.

