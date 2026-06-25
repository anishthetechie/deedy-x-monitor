# Deedy Watcher

A compliant, local monitoring agent that detects when **@deedydas** posts on
X/Twitter and emails **Anish** (`anish.lotake@utexas.edu`) immediately.

It dedupes posts (never alerts twice), classifies them by topic and signal, and
records every run in an audit log. It uses **human-over-the-loop** oversight:
once the notification policy is approved, normal alerts are sent automatically;
only policy/config changes need human approval.

## Status (MVP)

The pipeline runs end-to-end on **fake data**:

```bash
python -m deedy_monitor check --once --dry-run
```

The **official X API v2 source is implemented** (live fetching, user-ID
resolution + caching, reply/repost exclusion, `since_id` tracking, full error
handling). **Email is the implemented primary notification channel** over SMTP,
with a console fallback. With no `X_BEARER_TOKEN`, the app falls back to the
bundled fixture source; with no SMTP creds (or before activation) it falls back
to the console notifier — so dry-runs and tests always work.

### Email notifications

Email is the default channel (`NOTIFICATION_MODE=email`, `EMAIL_TO=anish.lotake@utexas.edu`).

1. Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM` in `.env`.
2. After approving real-email mode, set `DEEDY_EMAIL_ACTIVATED=true` — a **one-time**
   switch, not a per-email approval. Once set, a valid, unseen @deedydas post is
   emailed **immediately** (when dedupe is healthy and guardrails aren't exceeded).

Fallbacks (each prints a clear warning and still shows the alert):
- Missing SMTP creds → console output.
- SMTP set but `DEEDY_EMAIL_ACTIVATED` not yet true → console output.

The SMTP password is stored as a `SecretStr` and is **never** logged, returned in
error details, serialized, or written into the email. Subject line:
`New @deedydas post: {tags} — {signal} signal`. Body includes the text preview,
URL, created time, type, tags, signal, and a highlighted "why it matters" for
high-signal posts. Verify wiring any time with:

```bash
python -m deedy_monitor test-notification
```

### Live X API mode

Set `X_BEARER_TOKEN` in `.env` (and optionally `DEEDY_SOURCE=x_api`), then:

```bash
python -m deedy_monitor latest        # fetch the latest @deedydas posts
python -m deedy_monitor check --once  # full run against the live API
```

What the X source does:

- Resolves the handle to a user ID via `GET /2/users/by/username/{username}`,
  then **caches the ID** in local SQLite so later runs skip the lookup. A
  `author_id` set in `config/accounts.yaml` is used directly.
- Fetches authored posts via `GET /2/users/{id}/tweets`, requesting
  `id, text, created_at, author_id, conversation_id, referenced_tweets,
  entities, public_metrics`.
- **Excludes replies and retweets by default** (`exclude=replies,retweets`);
  quote posts remain included. `--include-replies` / `--include-reposts` (or the
  per-account YAML flags) widen this.
- Tracks newest-seen via `since_id`, normalizes each post to `DetectedPost`, and
  builds the canonical URL `https://x.com/{handle}/status/{post_id}`.
- Handles missing token, rate limits (429, reported — never bypassed), network
  timeouts (bounded retry), invalid users, empty responses, and malformed
  payloads — always returning a `SourceResult` instead of crashing. It never
  notifies, dedupes, or classifies.

## Install

Requires Python 3.11+.

```bash
python -m pip install -r requirements.txt
# or, as an editable package:
python -m pip install -e ".[dev]"
```

## Configure

```bash
cp .env.example .env          # then fill in values when ready
```

Key settings (see `.env.example` for all of them):

| Variable | Purpose | Default |
| --- | --- | --- |
| `X_BEARER_TOKEN` | Official X API token. If unset, uses fixture source. | _(empty)_ |
| `NOTIFICATION_MODE` | `email` (primary) or `console`. | `email` |
| `EMAIL_TO` | Recipient. | `anish.lotake@utexas.edu` |
| `SMTP_*` / `EMAIL_FROM` | SMTP credentials for real email. | _(empty)_ |
| `DEEDY_SOURCE` | Force a source: `fixture`, `x_api`, `approved_provider`. | auto |
| `DEEDY_EMAIL_ACTIVATED` | Must be `true` to enable real SMTP sending (first activation needs approval). | `false` |

Monitored accounts live in `config/accounts.yaml`.

Secrets are never logged, never committed (`.env` is gitignored), and never
stored in code.

### Monitor another account

The default monitored account is `@deedydas`. To watch a different one:

1. Set `DEFAULT_X_HANDLE=<handle>` in `.env` (just the handle, no `@`), **or**
   add an entry under `accounts:` in `config/accounts.yaml`:

   ```yaml
   accounts:
     - handle: someoneelse
       display_name: Someone Else
       include_replies: false
       include_reposts: false
       email_to: anish.lotake@utexas.edu
   ```

2. Changing the monitored account is **approval-gated** — the next real run is
   blocked until you run `python -m deedy_monitor approve-policy`.

For a one-off look without changing config, use `--handle` (this is flagged in
the audit as an `unexpected_monitored_account` for visibility):

```bash
python -m deedy_monitor latest --handle someoneelse
python -m deedy_monitor check --once --dry-run --handle someoneelse
```

## CLI

```bash
python -m deedy_monitor check --once          # one cycle: fetch -> dedupe -> classify -> notify -> audit
python -m deedy_monitor check --dry-run       # console notifications; never sends real email
python -m deedy_monitor check --include-replies
python -m deedy_monitor check --include-reposts
python -m deedy_monitor check --approve-policy # approve a pending config change + run
python -m deedy_monitor latest                # show what the source would return
python -m deedy_monitor test-notification     # verify the notification channel
python -m deedy_monitor audit latest          # most recent run (+ anomalies/changes)
python -m deedy_monitor audit summary             # aggregate totals (all runs)
python -m deedy_monitor audit summary --period day   # last 24h
python -m deedy_monitor audit summary --period week  # last 7d
python -m deedy_monitor approve-policy        # approve current config as baseline
```

## Oversight (human-over-the-loop)

Normal notifications send immediately — there is **no per-email review**. Every
run is written to the audit log (`audit_runs`) with: `run_id`, `started_at`,
`finished_at`, `account_handle`, `posts_fetched`, `new_posts`,
`duplicates_skipped`, `emails_sent`, `errors`, `rate_limit_warnings`, and
`anomaly_flags`.

**Anomaly detection** flags: too many emails in a run, too many emails in an
hour, repeated API failures, repeated SMTP failures, state-write failures,
config changes, and an unexpected monitored account.

**Approval-gated changes** (a sensitive-config fingerprint is compared to the
last approved baseline): changing `EMAIL_TO`, the monitored account, the source
provider, disabling dedupe, the rate limits, or enabling replies/reposts. A real
run with an unapproved change is **blocked** (nothing sent) until you run
`approve-policy` (or re-run with `--approve-policy`). Deleting state is likewise
operator-gated — there is no unguarded delete command.

How it works in practice:
1. The first run establishes the approved policy baseline (deployment = initial
   approval) and sends normally.
2. Every later run compares config to that baseline. No change → send
   immediately. Sensitive change → blocked and flagged until approved.
3. You review after the fact with `audit latest` / `audit summary`; anomalies and
   config changes are surfaced there.

### Disable auto-send

Auto-send is on by default. To stop the agent from sending automatically:

- **`AUTO_SEND_EMAIL=false`** (or `REVIEW_BEFORE_SEND=true`) in `.env` → runs
  become **detection-only**: posts are detected, classified, and audited, but
  **0 emails are sent** and dedupe state is left untouched, so nothing is lost.
  Re-enable and the pending posts go out on the next run. (Disabling auto-send is
  a safety reduction and does **not** require approval.)
- **`NOTIFICATION_MODE=console`** → routes alerts to stdout instead of email.
- **`--dry-run`** on any single run → console preview, never real email (works
  even when auto-send is disabled, since it's an explicit operator request).
- Per-account: set `auto_send_email: false` for an account in `accounts.yaml`.

## Make targets

```bash
make install            # install runtime + dev deps
make test               # pytest
make lint               # ruff
make check              # one live cycle
make dry-run            # one cycle, console only (no real email)
make test-notification  # send a sample notification
make audit              # show the latest audit run
```

## Deployment

### Docker

```bash
cp .env.example .env          # fill in X_BEARER_TOKEN, SMTP_*, etc.
docker compose build
docker compose run --rm deedy-monitor                  # one live check
docker compose run --rm deedy-monitor check --dry-run  # safe preview
docker compose run --rm deedy-monitor audit latest     # inspect last run
```

The image runs a single cycle and exits (it is a one-shot job, not a daemon).
SQLite state is persisted to `./data` on the host via a volume, so dedupe, the
policy baseline, and audit history survive across runs. Schedule it with host
cron or a systemd timer, e.g.:

```cron
0 * * * * cd /srv/deedy-x-monitor && docker compose run --rm deedy-monitor >> /var/log/deedy.log 2>&1
```

### GitHub Actions

A workflow at `.github/workflows/monitor.yml` runs **hourly** (`cron: "0 * * * *"`)
and can be **triggered manually** (workflow_dispatch). Configure these under
**Settings → Secrets and variables → Actions** (repository secrets):

`X_BEARER_TOKEN`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`,
`EMAIL_FROM`, `EMAIL_TO`.

Real email stays **off** until you also add `DEEDY_EMAIL_ACTIVATED=true`
(after approving first activation). Without it, alerts print to the run log
instead of sending — a safe default.

#### SQLite persistence in GitHub Actions (important)

GitHub Actions runners are **ephemeral**: the filesystem is wiped after every
run, so `deedy_monitor.sqlite3` does **not** survive on its own. The workflow
uses the **Actions cache** to carry state between runs, but this has real limits:

- **Eventual consistency / races:** the cache is best-effort. Overlapping or
  near-simultaneous runs can read a stale snapshot. (We set a `concurrency` group
  to avoid overlap, but it isn't a transactional guarantee.)
- **7-day eviction:** unused caches are deleted after 7 days, and there is a repo
  cache size cap — state can silently vanish.
- **No locking:** the cache is not a database; there's no real write-ahead/lock
  semantics across runs.

**Consequence:** if state is lost, dedupe resets and you may get a small burst of
re-notifications for recent posts (the per-run/per-hour guardrails cap the blast
radius), and the policy baseline re-bootstraps. This is acceptable for casual use
but not robust.

### Two deployment options

**Option 1 — Simple (GitHub Actions + cache).** Zero infra: use the included
workflow as-is. State rides in the Actions cache (`actions/cache`). Good for a
personal, low-stakes watcher; accept the persistence caveats above. Keep
`DEEDY_EMAIL_ACTIVATED` unset at first to verify via run logs, then enable.

**Option 2 — Recommended (VPS or hosted database).** For reliable, durable
state, run on a small always-on host (VPS, home server, container platform):

- Deploy the Docker image (above) with a persistent `./data` volume and schedule
  it via cron/systemd — SQLite then lives on durable disk with normal file
  locking and no eviction.
- Or point `DATABASE_URL` at a hosted/managed datastore and back the dedupe,
  policy, and audit tables with it (the storage layer is small and isolated in
  `state.py` / `audit.py`, so swapping the backend is contained). A managed DB
  gives you real durability, concurrency, and backups.

This option preserves dedupe across restarts, keeps the approved policy baseline
stable, and makes the hourly/anomaly accounting trustworthy.

## Architecture

```
Anish (human owner)
└── deedy-watch-lead (Head Agent / pipeline.py)
    ├── x-monitoring-agent     -> sources/ (fixture, x_api, approved_provider)
    ├── dedupe-state-agent     -> state.py (SQLite, source+post_id key)
    ├── classification-agent   -> classify.py (deterministic rules)
    └── notification-agent     -> notifications/ (email primary, console fallback)
Oversight/audit                -> audit.py (one AuditRun per run)
```

Data flows through typed models in `models.py`
(`DetectedPost`, `ClassificationResult`, `AppConfig`, `AuditRun`, ...).

## Compliance (hard rules)

Official APIs / approved providers only. **No** scraping, browser automation,
login cookies, unofficial libraries, or rate-limit bypassing. Dedupe failure
blocks notification to prevent spam. Spam guardrails cap emails per run/hour.

## Development

```bash
python -m pytest        # tests
python -m ruff check .  # lint
```

### Quality hooks (Claude Code)

`.claude/settings.local.json` registers a **PostToolUse** hook that runs after
every `Write`/`Edit`/`MultiEdit`. It invokes `.claude/hooks/post_edit_check.py`,
which performs a fast, side-effect-free check on the just-edited file:

- byte-compile (syntax check), then
- `ruff check` scoped to that single file.

It is deliberately conservative:

- It only acts on project Python files (`deedy_monitor/` or `tests/`) and
  ignores everything else (Markdown, JSON, files outside the repo).
- It never runs the full test suite or anything with side effects — too heavy
  for an after-every-edit hook.
- It is **non-blocking** (always exits 0): findings are printed for visibility
  but never interrupt the workflow. Run `make test` / `make lint` for the full
  gate before committing.

### Regression tests

`tests/test_regression.py` encodes one named end-to-end scenario per
constitution hard-rule, run through the real pipeline against a temp SQLite DB:

| Scenario | Test |
| --- | --- |
| No duplicate email | `test_no_duplicate_email` |
| New post sends immediately | `test_new_post_sends_immediately` |
| Reply excluded by default | `test_reply_excluded_by_default` |
| Repost excluded by default | `test_repost_excluded_by_default` |
| Quote included by default | `test_quote_included_by_default` |
| Missing X token handled gracefully | `test_missing_x_token_handled_gracefully` |
| Missing SMTP falls back to console | `test_missing_smtp_falls_back_to_console` |
| Config change requires approval | `test_config_change_requires_approval` |
| Guardrail suppresses extra emails | `test_guardrail_suppresses_extra_emails` |
| Audit log written | `test_audit_log_written` |

Run just the regression suite with:

```bash
python -m pytest tests/test_regression.py -v
```

### Test coverage map

| Module under test | Test file |
| --- | --- |
| X API adapter (resolve, fetch, errors, rate limit, timeout) | `tests/test_x_source.py` |
| Dedupe / state store | `tests/test_dedupe.py` |
| Classification (tags, signal, failure→unclassified) | `tests/test_classify.py` |
| Email + console notifications, secret-leak checks | `tests/test_notifications.py` |
| Audit, policy approval, anomaly detection | `tests/test_oversight.py` |
| Config loading + source resolution / graceful fallback | `tests/test_config.py` |
| Pipeline orchestration | `tests/test_pipeline.py` |
| CLI commands (Typer CliRunner) | `tests/test_cli.py` |
| End-to-end regression scenarios | `tests/test_regression.py` |

### Review council

A five-reviewer council (api-compliance, security, reliability, test-coverage,
product-ux) audited the codebase. All five **pass**; the one blocking finding —
no test for the X-token→fixture graceful fallback at the config layer — is fixed
by `tests/test_config.py`. Run the full gate with `make test && make lint`.
