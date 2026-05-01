<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Observability Module

Module M-25 provides metrics collection, structured logging, and health checking for the Light platform. It is designed to be lightweight, in-process, and zero-dependency beyond the standard library and `prometheus_client`.

---

## Table of Contents

- [Metrics Collector (`light.observability.metrics`)](#metrics-collector)
- [Structured Logger (`light.observability.audit`)](#structured-logger)
- [Health Checker](#health-checker)
- [Dashboard Integration](#dashboard-integration)

---

## Metrics Collector

**Module:** `light.observability.metrics`
**Spec:** [M-25 — Observability & Grafana](../specs/25-observability-grafana.md)

In-process metrics collection with Prometheus-compatible exposition. Supports counters, gauges, histograms, and summaries. All metrics are namespaced by module and can be scraped by Prometheus or exported to Grafana.

### Metric Types

| Type | Use Case | Example |
|------|----------|---------|
| Counter | Monotonically increasing events | `backtest_trades_total` |
| Gauge | Point-in-time values | `portfolio_equity` |
| Histogram | Latency distributions | `broker_request_duration_ms` |
| Summary | Quantile tracking | `fill_slippage_ratio` |

### Usage

```python
from light.observability.metrics import MetricsCollector

metrics = MetricsCollector(namespace="light")

# Counter
metrics.counter("trades_total").inc()

# Gauge
metrics.gauge("equity").set(portfolio.equity)

# Histogram
with metrics.histogram("broker_latency_ms").time():
    broker.get_quote("RELIANCE")

# Export for Prometheus
print(metrics.expose_prometheus())
```

---

## Structured Logger

**Module:** `light.observability.audit`

Durable JSONL audit log for every order, fill, kill-switch action, and broker request. Designed for replay, reconciliation, and post-mortem analysis.

### Log Schema

```json
{
  "domain": "broker|execution|kill_switch|portfolio",
  "event_id": "uuid",
  "event_type": "order_placed|fill_recorded|kill_triggered",
  "payload": {},
  "recorded_at": "2026-04-03T15:06:49.815250+00:00"
}
```

### Usage

```python
from light.observability.audit import AuditLog

audit = AuditLog(path="data/audit/2026-04-03/events.jsonl")
audit.record(
    domain="execution",
    event_type="fill_recorded",
    payload={
        "order_id": "ORD-001",
        "symbol": "RELIANCE",
        "quantity": 100,
        "price": 1350.5,
    },
)
```

### Replay

```python
# Replay all events for a single day
for event in audit.replay():
    if event["event_type"] == "fill_recorded":
        portfolio.apply_fill(event["payload"])
```

---

## Health Checker

Simple health-check endpoint for load balancers and monitoring systems.

```python
from light.observability.metrics import HealthChecker

health = HealthChecker()
health.register("data_store", lambda: data_store.is_connected())
health.register("broker", lambda: broker.is_connected())

status = health.check_all()
print(status.healthy)   # True / False
print(status.details)   # {"data_store": True, "broker": False}
```

---

## Dashboard Integration

The research and execution dashboards (M-08, M-17) consume metrics and audit logs for real-time visualization:

- **Research Dashboard** — Equity curves, rolling Sharpe, monthly return grids
- **Execution Dashboard** — Open positions, PnL, risk summary, kill-switch status

Both dashboards read from the same metrics collector and audit log, ensuring consistency between operational and analytical views.

---

## Test Coverage

| Test File | Tests | Key Validations |
|-----------|:-----:|-----------------|
| `test_observability.py` | 29 | Counters, gauges, histograms, structured logging |
| `test_audit_log.py` | 2 | Durable JSONL append/read, order snapshot round-trips |
