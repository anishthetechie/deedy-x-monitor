# Project Prompts Log

This file records the sequence of prompts given during the development of the
Deedy Watcher X-post monitoring agent, for reproducibility and review.

---

## Prompt 1 — Bootstrap the project

> Read CONSTITUTION.md, CLAUDE.md, and the local skill at `.claude/skills/x-post-monitor/SKILL.md`.
>
> Bootstrap the Deedy Watcher project. Build the smallest working MVP first.
>
> Requirements:
> - Use Python 3.11+.
> - Create the `deedy_monitor` package.
> - Create typed models for: AccountConfig, DetectedPost, ClassificationResult, NotificationTarget, SourceResult, AppConfig, AuditRun.
> - Create fixture/sample mode.
> - Create source adapter interface.
> - Create placeholder official X API adapter.
> - Create placeholder approved-provider adapter.
> - Create SQLite dedupe store.
> - Create placeholder email notification adapter.
> - Create console fallback notification adapter.
> - Create audit logging module.
> - Create Typer CLI commands: `check --once`, `check --dry-run`, `check --include-replies`, `check --include-reposts`, `latest`, `test-notification`, `audit latest`, `audit summary`.
> - Create `.env.example`.
> - Create `config/accounts.yaml`.
> - Default recipient must be `anish.lotake@utexas.edu`.
> - Default notification mode must be email.
> - Do not send real email yet.
> - Do not require human approval before normal notifications.
> - Use human-over-the-loop oversight.
> - Do not use global Claude skills.
> - Add pytest fixtures and basic tests.
> - Run pytest. Run ruff.
> - Stop when `python -m deedy_monitor check --once --dry-run` works with fake data.

---

## Prompt 2 — Implement the official X API source

> Use the local x-post-monitor skill. Implement the official X API source.
>
> Requirements:
> - Use `X_BEARER_TOKEN` from environment variables.
> - Resolve username `deedydas` to user ID if only username is configured.
> - Prefer storing and using user ID after resolution.
> - Fetch latest posts authored by @deedydas.
> - Use the official user posts endpoint.
> - Request fields: id, text, created_at, author_id, conversation_id, referenced_tweets, entities, public_metrics.
> - Exclude replies by default. Exclude reposts/retweets by default. Include quote posts by default.
> - Support `since_id` or equivalent latest-seen tracking.
> - Normalize each post into DetectedPost.
> - Build canonical post URL as: `https://x.com/{handle}/status/{post_id}`.
> - Handle: missing token, rate limits, network timeout, invalid user, empty response, malformed payload.
> - Do not send notifications from the source adapter.
> - Add mocked tests for all cases above.
> - Update README and `.env.example`.
> - Run pytest and ruff.
> - Then run api-compliance-reviewer and reliability-reviewer.

---

## Prompt 3 — SQLite dedupe and state persistence

> Use the local x-post-monitor skill. Implement SQLite dedupe and state persistence.
>
> Requirements:
> - Use SQLite to store seen posts.
> - Primary dedupe key: source + post_id.
> - Never notify twice for the same post.
> - Store: source, post_id, account_handle, text, url, created_at, first_seen_at, notified_at, post_type, tags, signal, raw_payload_hash.
> - Add run history table for audit logs.
> - Mark `notified_at` only after successful email send.
> - If state is unavailable, block sending to avoid duplicate spam.
> - Add tests for: first new post is saved, duplicate post is skipped, source + post_id uniqueness, dry-run does not mark notified, notification success marks notified, state failure blocks sending.
> - Run pytest and ruff.
> - Then run reliability-reviewer and test-coverage-reviewer.

---

## Prompt 4 — Email as the primary notification method

> Use the local x-post-monitor skill. Implement email as the primary notification method.
>
> Requirements:
> - Default `NOTIFICATION_MODE=email`. Default `EMAIL_TO=anish.lotake@utexas.edu`.
> - Use SMTP env vars: SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, EMAIL_FROM, EMAIL_TO.
> - If SMTP credentials are missing, fall back to console output with a clear warning.
> - Never log SMTP password.
> - Do not require human approval before every normal email.
> - Send email immediately when: post is from @deedydas, post is valid, post is unseen, dedupe layer is healthy, guardrails are not exceeded.
> - Add CLI command: `python -m deedy_monitor test-notification`.
> - Email should include: New post from @deedydas, post text preview, post URL, created time, post type, tags, signal level, why it matters if high-signal.
> - Subject format: `New @deedydas post: {tags} — {signal} signal`.
> - Add mocked email tests. Add tests proving normal new posts send immediately. Add tests proving SMTP secrets are not logged.
> - Run pytest and ruff.
> - Then run security-reviewer and product-ux-reviewer.

---

## Prompt 5 — Deterministic classification

> Use the local x-post-monitor skill. Add deterministic classification.
>
> Classify tags: AI, startups, venture_capital, career, immigration, india, tech, personal, other.
> Classify signal: high, normal, low.
>
> High signal examples: AI agents, LLMs, startups, fundraising, hiring, immigration, career advice, India tech, long-form threads, external links to essays or opportunities, market shifts, practical advice.
> Low signal examples: short jokes, casual replies, memes, personal one-liners.
>
> Rules:
> - Keep this deterministic and testable.
> - Do not call an LLM by default.
> - Classification failure must not block notification.
> - If classification fails, email should still send with `Signal: unclassified`.
>
> Update email notification so it includes: post text preview, post URL, created time, tags, signal, post type, why it matters if high-signal.
>
> Add realistic tests. Run pytest and ruff.
> Then run product-ux-reviewer and test-coverage-reviewer.

---

## Prompt 6 — Audit and oversight

> Use the local x-post-monitor skill. Add audit and oversight.
>
> Requirements:
> - Do not add per-email human review.
> - Add audit logging for every run.
> - Log: run_id, started_at, finished_at, account_handle, posts_fetched, new_posts, duplicates_skipped, emails_sent, errors, rate_limit_warnings, anomaly_flags.
> - Add CLI commands: `audit latest`, `audit summary`.
> - Add daily/weekly audit summary function.
> - Add anomaly detection for: too many emails in a run, too many emails in an hour, repeated API failures, repeated SMTP failures, state write failures, config changes, unexpected monitored account.
> - Human approval should be required for: changing EMAIL_TO, changing monitored account, changing provider, disabling dedupe, deleting state, changing rate limits, enabling replies/reposts.
> - Add tests proving: normal new posts send immediately, config changes require approval, guardrail violations suppress extra emails, audit logs are written.
> - Run pytest and ruff.
> - Then run reliability-reviewer and security-reviewer.

---

## Prompt 7 — Deployment support

> Use the local x-post-monitor skill. Add deployment support.
>
> Requirements:
> - Add Dockerfile. Add docker-compose.yml.
> - Add Makefile commands: make test, make lint, make check, make dry-run, make test-notification.
> - Add GitHub Actions workflow: runs hourly, can be manually triggered, uses GitHub Secrets for X_BEARER_TOKEN, SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, EMAIL_FROM, EMAIL_TO.
> - Explain SQLite persistence limitations in GitHub Actions.
> - Provide two deployment options: (1) Simple GitHub Actions cache/artifact SQLite strategy, (2) Recommended VPS or hosted database strategy.
> - Update README with: local setup, env vars, GitHub Actions setup, Docker setup, how to monitor another account, how human-over-the-loop oversight works, how to disable auto-send.
> - Run pytest and ruff.
> - Then run reliability-reviewer.

---

## Prompt 8 — Local Claude Code quality hooks and regression checks

> Use the local x-post-monitor skill. Add local Claude Code quality hooks and regression checks.
>
> Requirements:
> - Add `.claude/settings.local.json`.
> - Configure hooks so that after file edits, the system can run lightweight checks where safe.
> - Add regression test scenarios for: no duplicate email, new @deedydas post sends immediately, reply excluded by default, repost excluded by default, quote included by default, missing X token handled gracefully, missing SMTP falls back to console, config change requires approval, guardrail violation suppresses extra emails, audit log written.
> - Add README section explaining hooks and regression tests.
> - Run pytest and ruff.
> - Then run test-coverage-reviewer and security-reviewer.

---

## Prompt 9 — Final review council

> Use the local reviewer agents. Run a final review council with: api-compliance-reviewer, security-reviewer, reliability-reviewer, test-coverage-reviewer, product-ux-reviewer.
>
> Each reviewer must inspect the codebase and output: blocking issues, non-blocking improvements, exact files affected, recommended fixes, pass / needs-changes verdict.
>
> After reviewers finish: fix all blocking issues; re-run pytest, ruff check ., `check --once --dry-run`, `test-notification`, `audit latest`; update README; produce a final readiness report explaining how the system works, agent team architecture, Head Agent and specialist agents, human-over-the-loop oversight, what credentials are needed, how email notifications work, how dedupe works, how audit logs work, deployment options, limitations of X API access.

---

## Prompt 10 — Fix notification selection (console fallback bug)

> The app is falling back to console even though `.env` has SendGrid SMTP config. Important: do not print or expose SMTP_PASSWORD. Debug and fix notification selection.
>
> Expected behavior: NOTIFICATION_MODE=email, SMTP_HOST=smtp.sendgrid.net, SMTP_PORT=587, SMTP_USERNAME=apikey, SMTP_PASSWORD set, EMAIL_FROM verified in SendGrid, EMAIL_TO=anish.lotake@utexas.edu, DEEDY_EMAIL_ACTIVATED=true.
>
> Requirements:
> - Confirm `.env` is loaded from the project root.
> - Confirm python-dotenv is called before AppConfig is built.
> - Confirm NOTIFICATION_MODE=email selects SMTP notification, not console.
> - Confirm DEEDY_EMAIL_ACTIVATED=true allows real sending.
> - Confirm missing SMTP values are the only reason to fall back to console.
> - Add a safe diagnostic command: `python -m deedy_monitor config doctor` (show present/missing fields without exposing secrets).
> - Fix `python -m deedy_monitor test-notification` so it uses SMTP when email config is valid.
> - Add tests for: valid email config selects SMTP, missing SMTP_PASSWORD selects console fallback, DEEDY_EMAIL_ACTIVATED=false selects console fallback, SMTP_PASSWORD is never logged.
> - Run pytest and ruff.

---

## Prompt 11 — Document prompts and push to GitHub

> Please make a .md file for all the prompts I've given you so far and store it in the project folder. Also, push the entire code to my GitHub.
