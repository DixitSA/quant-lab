# Development environment · 2026-11-26 EST

| Observed here | Value |
| --- | --- |
| New project | `D:\Vibecoded Projects\quant-lab` |
| Windows | Windows NT 10.0.19045, Intel i5-9600K, 6 logical processors, 34,216,632,320 bytes RAM, about 51 GB free on D: at inspection |
| Tools | Git 2.53.0.windows.2, GitHub CLI 2.91.0, uv 0.11.32, Codex CLI 0.171.0-alpha.13 |
| Python | uv discovered installed CPython 3.12.10. The sandbox's bare `python` command was unavailable. Other installed interpreters are irrelevant to this project. |
| Containers | No Docker runtime on Windows PATH. Existing WSL Ubuntu 26.04 had no docker, podman, docker-compose or Docker socket. Local syntax validation uses an official standalone Compose v5.8.0 binary, SHA-256 `0c2d9245a5f61e8e3cc85009b8b4888fa82fded08239d28bd6da5ca818eda2b2`, under ignored `runtime/tools/`. |
| Deployment target | User-specified dedicated headless Ubuntu, Intel i5-8500T, 24 GB RAM, CPU only. Host access and measurements pending. |
| GitHub | Empty private `DixitSA/quant-lab` created and verified; local origin configured. No push authorized. |

Upstream Freqtrade image index `sha256:0cc4b6dc9b16e0516d27efae1765e925da7d6aea5c8f3c3825930ffe3098d7c7` contains Linux amd64 manifest `sha256:956c03780934eeb93734a1f352e7e150b73becdafa3767a947a25ad2422fba2e`. Docker Hub reported 311,347,232 compressed bytes for this platform. Actual runtime memory and cold-start time remain to be measured on target. [Image metadata](https://hub.docker.com/r/freqtradeorg/freqtrade/tags?name=2026.10) · [Compose release](https://github.com/docker/compose/releases/tag/v5.8.0)

Codex in this environment exposes bounded worker and judge models and `codex exec` with model selection, sandbox selection and ephemeral mode. Project skills are plain reviewed Markdown. No extra orchestration server, global skill installation or recurring job is required. The current milestone used interactive supervision for permission-scoped local writes and public network requests.
