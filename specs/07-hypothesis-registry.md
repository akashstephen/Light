<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Module: Hypothesis Registry

| Field | Value |
|-------|-------|
| **ID** | M-07 |
| **Phase** | 1 |
| **Priority** | P2 Parallel (independent) |
| **Effort** | 0.5 weeks |
| **Architecture Refs** | Section 5.3, 6, 20.2 — Hypothesis Object & Research Harness |
| **Status** | `[ ]` Not Started |

## Purpose

Structured storage and lifecycle tracking for research hypotheses. Enforces pre-registration: hypothesis must be formalized BEFORE running the backtest. Prevents p-hacking and post-hoc rationalization. Git is the database.

## Scope

### In Scope
- Hypothesis manifest JSON template with required fields
- Pre-registration template (filed before backtest)
- Experiment config template
- Status lifecycle: draft → submitted → pre_registered → testing → test_complete → promoted_to_paper → promoted_to_live → cemetery
- Git-based versioning of all files
- Sample hypotheses as examples

### Out of Scope (Deferred)
- Automated hypothesis generation (Phase 6, M-30)
- Database backend (JSON + git is sufficient for Phase 1-3)
- Novelty scoring or duplicate detection

## Dependencies

### Requires (Upstream)
| Module | What It Provides | Hard/Soft |
|--------|-----------------|-----------|
| None | Independent module | — |

### Required By (Downstream)
| Module | What It Needs | Hard/Soft |
|--------|--------------|-----------|
| M-18: Strategy Registry | Promoted hypotheses become strategies | Hard |
| M-30: Hypothesis Discovery | Extends with auto-generation | Hard |

## Interface

### Hypothesis Schema

```json
{
  "hypothesis_id": "HYP-000001",
  "status": "draft",
  "hypothesis_statement": "Stocks in the top quintile of 12-1 month momentum...",
  "mechanism": "Behavioral underreaction, institutional herding...",
  "null_hypothesis": "After Indian costs, the momentum effect is zero...",
  "signal_definition": {"type": "momentum", "lookback": 252, "skip": 21},
  "instrument_universe": "nifty200",
  "entry_rule": "Top quintile by signal, equal weight",
  "exit_rule": "Exit when drops out of top quintile at next rebalance",
  "holding_period": "~1 month",
  "test_plan": "Walk-forward: 7yr train, 1yr test, 6mo step",
  "kill_criteria": "OOS Sharpe 95% CI lower bound < 0.3 after costs",
  "created_at": "2026-04-15T10:30:00",
  "updated_at": "2026-04-15T10:30:00",
  "author": "akash"
}
```

### Directory Structure

```
registry/
  hypotheses/
    HYP-000001.json
    HYP-000002.json
  pre_registrations/
    PRE-HYP-000001.json
  experiments/
    EXP-000001.json
```

## Key Design Decisions

1. **Git is the database** — JSON files versioned in git. No external DB needed until Phase 4+.
2. **Status lifecycle enforced** — transitions only move forward. Can't skip from draft to testing.
3. **Pre-registration is mandatory** — no backtest result is valid without a pre-filed hypothesis.
4. **Kill criteria defined upfront** — what would make you reject this hypothesis. Defined before testing.
5. **Keep it lightweight** — 5 minutes to file a hypothesis, not 2 hours. Only required fields.

## Acceptance Criteria

- [ ] Hypothesis JSON schema validates correctly
- [ ] Pre-registration template exists and is usable
- [ ] Status transitions work (can't skip from draft to testing)
- [ ] 3 sample hypotheses filed as examples (momentum, trend, mean-reversion)
- [ ] Experiment config template links to hypothesis ID
- [ ] Files stored in registry/ directory, versioned in git

## Risks

| Risk | Probability | Mitigation |
|------|-------------|------------|
| Process overhead discourages research | MEDIUM | Keep templates minimal. Only required fields. 5 minutes to file. |
| Researcher bypasses pre-registration | HIGH | Discipline, not tooling, enforces this. Add a pre-commit hook that checks for pre-registration before accepting backtest results. |

## Architecture References

| Topic | Section | Description |
|-------|---------|-------------|
| Hypothesis object schema | 5.3 | Full field definitions |
| Hypothesis lifecycle | 5.9 | Status transitions |
| JSON schema artifact | 20.2 | Concrete schema example |
| Research harness pipeline | 6 | Idea-to-evidence flow |
