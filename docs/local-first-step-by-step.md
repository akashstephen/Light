<!--
Copyright 2026 Akash Stephen
SPDX-License-Identifier: Apache-2.0
-->

# Local-First Step-by-Step Runbook

This is the single end-to-end checklist for running Light in the current
approved operating model:

- your **local machine** does the real work: code, data rebuilds, research, and
  backtests
- the **GCP VM** exists mainly to provide the **whitelisted static IP** for
  ICICI/Breeze traffic over WireGuard
- `data/clean` is the canonical research dataset
- `data/audit` and `data/shadow` are evidence paths and should be preserved

Use this guide when you want to set the system up from scratch, rebuild the
local dataset, validate broker connectivity, and get back to a known-good local
research baseline.

## Step 1: Prepare the local machine

Install the baseline tools:

- Python 3.11+
- `uv`
- Git
- WireGuard tools

Clone the repo and install the full local runtime:

```bash
git clone https://github.com/akashstephen/Light.git
cd Light

uv sync --extra broker --extra alerts --extra dashboard --extra dev
```

Optional but recommended sanity check:

```bash
uv run ruff check src/ tests/
uv run pytest -q
```

## Step 2: Prepare the VM as a static-IP gateway

The VM should stay lightweight. Its primary job is to act as a WireGuard gateway
for Breeze traffic, not as the main research machine.

On the VM:

1. keep a persistent Linux VM with the whitelisted public IP
2. install WireGuard
3. keep a minimal Light runtime available as a rollback path
4. set the timezone to `Asia/Kolkata`
5. keep `/etc/wireguard`, any fallback checkout, and durable logs on persistent
   disk

If the VM has a normal working checkout of Light, install the broker runtime:

```bash
uv sync --extra broker --extra alerts --extra dev
```

If the VM is only a copied checkout, the wrapper scripts can also fall back to a
repo-local `.venv/bin/python`.

## Step 3: Generate WireGuard client keys on the local machine

Run:

```bash
scripts/generate_wireguard_client_keys.sh
```

Save the generated files outside the repo and copy the printed **client public
key**.

## Step 4: Configure the VM WireGuard gateway

SSH to the VM and run:

```bash
sudo WG_CLIENT_PUBLIC_KEY='<client-public-key>' \
  WG_CLIENT_SOURCE_CIDR='<your-public-ip>/32' \
  scripts/setup_wireguard_gateway.sh
```

Important notes:

- `WG_CLIENT_SOURCE_CIDR` keeps the gateway pinned to your current public `/32`
- if `ufw` is active, the script opens `UDP/51820`
- the script also installs the TCP MSS clamp needed to prevent PMTU blackholes
  where the tunnel comes up but larger broker responses hang

Copy the **server public key** that the script prints.

## Step 5: Render the local WireGuard profiles

On the local machine, render the bootstrap profile first:

```bash
WG_SERVER_PUBLIC_KEY='<server-public-key>' \
WG_ENDPOINT='<vm-public-ip>:51820' \
scripts/render_wireguard_client_config.sh --bootstrap
```

Then render the full-tunnel profile:

```bash
WG_SERVER_PUBLIC_KEY='<server-public-key>' \
WG_ENDPOINT='<vm-public-ip>:51820' \
scripts/render_wireguard_client_config.sh
```

Default output files:

- bootstrap: `~/.config/light/wireguard/light-static-bs.conf`
- full tunnel: `~/.config/light/wireguard/light-static-ip.conf`

## Step 6: Bring the tunnel up safely on macOS

Do **not** start with the full-tunnel profile first.

Use this sequence:

```bash
export PATH="/usr/local/bin:$PATH"

sudo wg-quick up "$HOME/.config/light/wireguard/light-static-bs.conf"
# verify handshake/reachability first
sudo wg-quick down "$HOME/.config/light/wireguard/light-static-bs.conf"

sudo wg-quick up "$HOME/.config/light/wireguard/light-static-ip.conf"
```

If your Mac loses connectivity after enabling the full tunnel:

```bash
export PATH="/usr/local/bin:$PATH"
sudo wg-quick down "$HOME/.config/light/wireguard/light-static-ip.conf"
```

Then go back to the bootstrap profile and re-verify the gateway before trying
the full tunnel again.

## Step 7: Install local Breeze credentials

The preferred steady state is to keep Breeze credentials on the **local
machine**, not only on the VM.

Run:

```bash
scripts/setup_breeze_credentials.sh
```

This writes a secure local env file, normally:

```text
~/.config/light/breeze.env
```

Required values:

- `BREEZE_API_KEY`
- `BREEZE_API_SECRET`
- at least one of:
  - `BREEZE_SESSION_TOKEN` (preferred)
  - `BREEZE_API_SESSION`

Prefer keeping `BREEZE_SESSION_TOKEN` when available. It is the more reliable
local steady state for tunnelled broker flows.

## Step 8: Verify static-IP egress and broker readiness

First prove that local traffic is leaving through the VM static IP:

```bash
LIGHT_EXPECTED_EGRESS_IP=<vm-static-ip> scripts/verify_static_ip_egress.sh
```

Then run the local broker preflight:

```bash
LIGHT_REQUIRE_STATIC_IP_EGRESS=1 \
LIGHT_EXPECTED_EGRESS_IP=<vm-static-ip> \
scripts/phase0_preflight_check.sh
```

Then run the direct auth check:

```bash
uv run --extra broker python -m light.execution auth-check --json
```

If this fails:

1. verify the current public IP first
2. do **not** rotate credentials until the tunnel path itself is proven
3. if the static IP is correct but quotes hang, inspect:
   - GCP ingress for `UDP/51820`
   - VM host firewall / `ufw`
   - the VM TCP MSS clamp

## Step 9: Run a small broker smoke test

Use the existing verification wrapper before relying on the path:

```bash
scripts/run_breeze_bootstrap_verification.sh equity \
  --start <trading-day> \
  --end <trading-day> \
  --symbol RELIANCE \
  --json
```

And for a small options sample:

```bash
scripts/run_breeze_bootstrap_verification.sh options \
  --start <trading-day> \
  --end <trading-day> \
  --underlying NIFTY \
  --expiry <known-liquid-expiry> \
  --option-type CE \
  --strike <known-liquid-strike> \
  --limit 1 \
  --json
```

Do not treat the local-through-tunnel path as ready until these succeed.

## Step 10: Rebuild a clean local dataset into staging

Use the staged rebuild wrapper so you do **not** overwrite canonical `data/`
until validation passes:

```bash
scripts/run_local_dataset_rebuild.sh \
  --staging-data-dir data/rebuild-local \
  --start 2024-01-01 \
  --end <rebuild-end-date> \
  --expected-egress-ip <vm-static-ip>
```

What this does:

1. rebuilds public bhavcopy equity history into `data/rebuild-local/`
2. verifies static-IP egress before the broker-backed step
3. refreshes the options master
4. backfills a **narrow** Nifty validation slice
5. runs the existing local Nifty options validation backtest

Important behavior:

- the **equity** leg uses the full rebuild range
- the **options** leg intentionally does **not** replay the full equity date
  range against today's listed contracts
- the default options validation slice is:
  - last `30` days
  - nearest `1` upcoming expiry
  - `CE` only

That narrow default exists because a brand-new options master only contains
contracts ICICI lists **today**. Using a huge historical range against only
current listed contracts mostly creates empty requests.

## Step 11: If equity succeeded but the options/backtest leg failed, rerun only that part

Do **not** rerun the public bhavcopy leg if you only need to repair the
broker-backed slice.

Use:

```bash
scripts/run_local_dataset_rebuild.sh \
  --options-only \
  --staging-data-dir data/rebuild-local \
  --end <rebuild-end-date> \
  --expected-egress-ip <vm-static-ip>
```

Useful knobs:

```bash
scripts/run_local_dataset_rebuild.sh \
  --options-only \
  --staging-data-dir data/rebuild-local \
  --end <rebuild-end-date> \
  --expected-egress-ip <vm-static-ip> \
  --options-backfill-days 45 \
  --options-upcoming-expiries 1 \
  --options-option-type CE
```

Use this path whenever the staged equity data is already good and you want a
modular retry.

## Step 12: Validate the staged clean dataset

Before promotion, confirm:

1. yearly equity parquet files exist under:

```text
data/rebuild-local/clean/ohlcv/equity/
```

2. the staged options parquet exists under:

```text
data/rebuild-local/clean/options/nifty/<year>/<expiry>.parquet
```

3. the validation backtest runs against staged **clean** data:

```bash
scripts/run_nifty_options_validation.sh --data-dir data/rebuild-local/clean
```

Important note:

- the validation runner and `DataStore` expect the **clean-data root**
- use `data/clean` or `data/rebuild-local/clean`
- do **not** point them at the repo-level `data/` root

## Step 13: Promote the staged rebuild into canonical `data/`

When staging is validated, promote it:

```bash
scripts/promote_staged_local_dataset.sh \
  --staging-data-dir data/rebuild-local \
  --yes
```

This:

- promotes staged `clean/raw/features` into canonical `data/`
- backs up the previous trees under `data/backups/<timestamp>/`
- preserves `data/audit/` and `data/shadow/`

## Step 14: Verify the canonical dataset

After promotion, rerun the validation backtest on canonical clean data:

```bash
scripts/run_nifty_options_validation.sh --data-dir data/clean
```

At this point:

- local research data should live under `data/clean`
- raw supporting files should live under `data/raw`
- audit evidence should still be under `data/audit`
- shadow evidence should still be under `data/shadow`

## Step 15: Run local backtests from canonical data

For the proven local options checkpoint:

```bash
scripts/run_nifty_options_validation.sh --data-dir data/clean
```

For broader strategy work, point research/backtest flows at the canonical local
dataset under `data/clean`.

## Step 16: Capture the remaining market-hours broker evidence

The remaining broker-readiness evidence gap is a **market-hours**
`shadow-observe` run from the local machine while the tunnel is active:

```bash
scripts/run_shadow_quote_observation.sh \
  --symbol RELIANCE \
  --duration-seconds 300 \
  --poll-interval-seconds 15 \
  --json
```

Do not treat after-hours quote polling as the final readiness gate. The useful
proof is repeated successful quotes during market hours with persisted evidence
under `data/shadow/` and `data/audit/`.

## Step 17: Decide what to keep on the VM

Recommended steady state:

- keep the VM running as the static-IP WireGuard gateway
- keep a minimal fallback Light runtime there
- keep local Breeze credentials as the primary path

You can remove VM-side broker credentials later for safety, but the safest time
to do that is **after**:

1. local tunnel egress is stable
2. local auth/preflight works repeatedly
3. staged rebuilds and local backtests work
4. market-hours `shadow-observe` has been captured successfully

### Optional: park the gateway VM when you are done for the day

From the local machine:

```bash
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

sudo wg-quick down "$HOME/.config/light/wireguard/light-static-ip.conf" 2>/dev/null || true
sudo wg-quick down "$HOME/.config/light/wireguard/light-static-bs.conf" 2>/dev/null || true

gcloud compute instances stop <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c \
  --quiet
```

### Bring the gateway back remotely next time

From the local machine:

```bash
gcloud compute instances start <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c
```

Confirm that it is running:

```bash
gcloud compute instances describe <vm-instance-name> \
  --project <gcp-project-id> \
  --zone asia-south1-c \
  --format='value(status,networkInterfaces[0].accessConfigs[0].natIP)'
```

Then bring WireGuard back up and re-verify egress:

```bash
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

sudo wg-quick up "$HOME/.config/light/wireguard/light-static-ip.conf"

LIGHT_EXPECTED_EGRESS_IP=<YOUR_VM_STATIC_IP> scripts/verify_static_ip_egress.sh
```

## Step 18: Recovery and rollback

If something breaks:

### Re-run only the options leg

```bash
scripts/run_local_dataset_rebuild.sh \
  --options-only \
  --staging-data-dir data/rebuild-local \
  --end <rebuild-end-date> \
  --expected-egress-ip <vm-static-ip>
```

### Rebuild a fresh staged dataset

```bash
scripts/run_local_dataset_rebuild.sh \
  --staging-data-dir data/rebuild-local \
  --start 2024-01-01 \
  --end <rebuild-end-date> \
  --expected-egress-ip <vm-static-ip> \
  --reset-staging
```

### Roll back to a previous canonical dataset

Inspect:

```text
data/backups/<timestamp>/
```

and restore the prior `clean/raw/features` trees if needed.

## Step 19: Troubleshooting checklist

### Problem: turning on WireGuard kills internet on the Mac

Do this:

1. bring the full-tunnel profile down
2. bring up the bootstrap profile first
3. verify handshake/reachability
4. only then enable the full tunnel

### Problem: static-IP egress passes but broker quotes still hang

Check all three:

1. GCP ingress for `UDP/51820`
2. VM host firewall / `ufw`
3. VM TCP MSS clamp on forwarded SYN packets

### Problem: local auth fails but the VM fallback still works

Do this:

1. verify the local public IP is actually the VM static IP
2. refresh or re-add `BREEZE_SESSION_TOKEN`
3. keep `BREEZE_API_SESSION` too if you have it

### Problem: options rebuild returns many empty contracts

This usually means the requested slice is too broad relative to the live options
master. Narrow it with:

- `--options-backfill-days`
- `--options-upcoming-expiries`
- `--options-option-type`

### Problem: the validation backtest says no local options expiries are available

Make sure you pointed it at the **clean-data root**, for example:

```bash
scripts/run_nifty_options_validation.sh --data-dir data/clean
```

not:

```bash
scripts/run_nifty_options_validation.sh --data-dir data
```

## Step 20: The short version

If you already know the system and just want the high-level flow:

1. bring up WireGuard safely
2. verify static-IP egress
3. run preflight and auth-check
4. run staged local rebuild
5. rerun `--options-only` only if needed
6. validate staged clean data
7. promote staged data
8. run canonical local backtests from `data/clean`
9. capture market-hours `shadow-observe`
10. only then consider deleting VM-side fallback credentials
