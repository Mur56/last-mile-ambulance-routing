# Secret-file workflow

## Rules

- Never place an API key, database password, session secret, object-store credential, or signed
  authorization in `.env*`, Compose YAML, source code, screenshots, logs, issue text, or exports.
- `.secrets/` is ignored by Git and must remain within the project workspace with restricted ACLs.
- Compose mounts individual files read-only below `/run/secrets`; application settings receive only
  `*_FILE` paths.
- Do not run `docker compose config` with a tool that expands or records secret-file contents.
- Do not use `Get-Content`, `type`, `echo`, or shell tracing on secret files.

## Initialize

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-dev-secrets.ps1
```

The script generates high-entropy development credentials, derives database URL secret files, and
uses `Read-Host -AsSecureString` for the OpenAI key. It prints only a count of files handled.

To build an Ollama-only environment without entering an OpenAI key:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-dev-secrets.ps1 -SkipOpenAIKey
```

This creates an empty ignored mount file because Compose validates declared secret sources. The API
sets `REMOTE_LLM_ALLOWED=false` in Ollama-only mode and must reject use of that empty value.

## Rotate the OpenAI key

1. Create a replacement project-scoped key and configure provider-side limits/alerts.
2. Stop application services.
3. Run:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-dev-secrets.ps1 -RotateOpenAIKey
   ```

4. Start the application and run a synthetic-only provider health check.
5. Revoke the old provider key and record the rotation event without recording either value.

`-ForceInfrastructureSecrets` changes database/object-store/session credentials and is not a routine
rotation command: existing volumes will no longer accept the regenerated values. Use it only with a
reviewed coordinated rotation or a separately approved disposable-environment teardown.

## Suspected exposure

Stop OpenAI-enabled services, revoke the provider key, preserve privacy-safe evidence, notify the
project supervisor/security owner, rotate the key, and audit provider usage/budget records. Do not
paste the suspected key into a scanner or support message.
