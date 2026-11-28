# Supported environments

The project pins CPython 3.12, Freqtrade 2026.10 and platform-specific dependency wheels through `uv.lock`. The supported research targets are Windows x64 and Linux x86-64. A headless Ubuntu host with six CPU cores and 24 GB of memory ran the three independent paper workers and hourly research service in the recorded deployment.

The research collector and reviewer use Python's standard library. Systemd deployment requires a Linux user manager. Telegram reporting and subscription-backed Codex review are optional integrations. Reviewing the experiments, checking their evidence hashes and running the test suite require neither account. The Compose file pins the upstream engine image by digest. [Project setup](../README.md) · [Paper deployment](operations.md)
