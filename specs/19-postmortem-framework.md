<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Postmortem Framework

| Field | Value |
|-------|-------|
| **ID** | M-19 |
| **Phase** | 3 |
| **Priority** | P3 Enhancement |
| **Effort** | 0.5 weeks |
| **Architecture Refs** | Section 15.11-15.12 — Postmortem & Incident Review |
| **Status** | `[ ]` Not Started |

## Purpose

Templates and process for structured learning from failures. Postmortem template for strategy failures, incident review template for operational failures. Every failure makes the system smarter.

## Scope

### In Scope
- Postmortem template: what happened, timeline, root cause, what went well, what went poorly, action items
- Incident review template (operational failures)
- Filed in `registry/postmortems/` as markdown
- Blameless process — focus on systems, not individuals
- Monthly review of postmortems for patterns

### Out of Scope (Deferred)
- Automated postmortem-to-hypothesis pipeline (Phase 6)
- Severity classification system

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| M-18: Strategy Registry | Context for what failed | Soft |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-32: Strategy Cemetery | Failure analysis for retired strategies | Soft |

## Acceptance Criteria

- [ ] Postmortem template exists and is usable
- [ ] Incident review template exists
- [ ] At least 1 postmortem or incident review completed (even practice)
- [ ] Action items tracked to completion

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Postmortem template | 15.11 | Template structure |
| Incident review | 15.12 | Operational failure review |
| Condensed template | 20.11 | Concrete artifact |
