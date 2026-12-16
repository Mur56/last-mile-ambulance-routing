# Windows one-time setup

The current verification machine has Python 3.11.8, WSL 2, and Docker Desktop installed. This
section is the repeatable path for a fresh Windows host. Installation remains a deliberate
user/admin action; no project script enables Windows features, accepts licences, or reboots the
computer.

## Required software

1. Install or retain Python **3.11.8** and ensure either `py -3.11` or `python` is available.
2. From an elevated PowerShell opened by the user, enable the WSL 2 platform according to
   Microsoft's current instructions, then reboot if Windows requests it. A separate Ubuntu (or
   other general-purpose Linux) distribution is **not required** for this project. Docker Desktop
   creates and manages its own `docker-desktop` WSL 2 distribution; `wsl --list --verbose` may
   therefore list only `docker-desktop`, which is sufficient.
3. Install Docker Desktop for Windows from Docker's official installer, explicitly review its current
   educational-use terms, select the WSL 2 backend, and start Docker Desktop. An institution-managed
   Linux Docker Engine may be used instead.
4. Ensure `docker` and `docker compose` are on `PATH`. Git and PowerShell 7 are recommended; Windows
   PowerShell 5.1 can run the supplied scripts.

Do not install an unofficial Docker package, expose the Docker daemon over unauthenticated TCP, or
copy someone else's WSL/Docker data volume.

## Verification

From the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check-prerequisites.ps1
```

Expected checks are Python 3.11.x, Docker CLI, a running Docker daemon, the modern
`docker compose` plugin (major version 2 or newer), and WSL status. The script reports missing
components and exits nonzero; it never changes the machine.

## Resource guidance

For the core development profile, allocate at least 8 GB RAM and 4 CPU cores to Docker. The full
Ollama and simulation profiles need more memory, storage, and time. Keep at least 25 GB free for the
initial images and volumes; network/model artifacts increase this substantially.
