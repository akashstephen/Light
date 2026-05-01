<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 0.1.x   | :white_check_mark: |

## Reporting a Vulnerability

If you discover a security vulnerability in Light, please report it responsibly.

**Do not open a public GitHub issue for security vulnerabilities.**

Instead, email: **akash.stephen@example.com** (replace with your actual security contact)

Please include:
- A description of the vulnerability
- Steps to reproduce
- Potential impact
- Suggested fix (if any)

You can expect:
- Acknowledgment within 48 hours
- Initial assessment within 7 days
- Resolution timeline communicated transparently

## Security Considerations

### Credential Handling

- API keys and session tokens are **never** committed to the repository
- Use `scripts/setup_breeze_credentials.sh` to create secure env files (mode 600)
- The `.gitignore` blocks `.env`, `*.env`, `credentials*`, `secrets*`, and key files
- Breeze credentials should reside outside the repo (default: `~/.config/light/breeze.env`)

### Kill Switch

The kill-switch module (`light.safety.kill_switch`) provides emergency order cancellation. The override secret must be stored outside the repository and never logged.

### Audit Logging

All broker requests, fills, and kill-switch actions are written to durable JSONL audit logs. These logs may contain order details but redact API keys.

### WireGuard Tunnel

Broker traffic egresses through a WireGuard tunnel to a static-IP VM. Ensure:
- VM firewall restricts access to necessary ports only
- WireGuard private keys are not committed to the repo
- Bootstrap profiles are used for initial macOS bring-up

## Dependencies

Light uses `uv` for dependency management. Run `uv audit` or `pip-audit` periodically to check for known vulnerabilities in dependencies.

```bash
uv run pip-audit --desc
```
