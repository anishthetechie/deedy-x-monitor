\# CLAUDE.md



\## Project: Deedy Das X Post Monitor Agent



You are building a production-quality local Claude Code automation system that detects whenever Deedy Das posts something new on X/Twitter and emails the user immediately.



This is not a single bot. This is an agent team coordinated by a Head Agent.



\## Default monitored account



\- Display name: Deedy Das

\- X handle: @deedydas

\- Profile URL: https://x.com/deedydas



\## Primary user



\- Name: Anish Lotake

\- Email notification recipient: anish.lotake@utexas.edu



\## Main goal



Notify Anish immediately whenever @deedydas publishes a new qualifying X post.



The system should support:

\- Original posts

\- Optional replies

\- Optional reposts

\- Optional quote posts

\- Deterministic topic classification

\- Immediate email notification

\- Audit logging

\- Human-over-the-loop oversight



\## Important compliance rule



Use official APIs or user-configured approved providers only.



Do not:

\- Scrape X pages

\- Use browser automation

\- Use login cookies

\- Bypass rate limits

\- Use unofficial scraping libraries

\- Store or expose secret tokens

\- Spam notifications



If X API credentials are missing, the app should fail gracefully and explain what is needed.



\## Human oversight model



Do not require human approval before every normal notification.



Use human-over-the-loop oversight:

\- Human approves the policy before deployment.

\- Agent sends normal notifications immediately.

\- Human reviews audit logs and anomaly reports after the fact.

\- Human approval is required for policy/config changes.



Approval required for:

\- First activation of real email mode

\- Changing EMAIL\_TO

\- Changing SMTP credentials

\- Changing monitored account

\- Enabling replies/reposts

\- Switching from official X API to a third-party provider

\- Deleting state

\- Disabling dedupe

\- Changing rate limits

\- Any paid API plan



Approval not required for:

\- Checking X API

\- Detecting new posts

\- Classifying posts

\- Sending email for a valid unseen @deedydas post

\- Writing audit logs

\- Marking a post as notified



\## Preferred tech stack



Use Python 3.11+.



Preferred libraries:

\- httpx

\- pydantic

\- typer

\- python-dotenv

\- PyYAML

\- sqlite

\- tenacity

\- rich

\- pytest

\- ruff



Keep the code small, clean, and modular.



\## Agent team architecture



Human Owner:

\- Anish



Head Agent:

\- deedy-watch-lead



Operational specialist agents:

1\. x-monitoring-agent

2\. dedupe-state-agent

3\. classification-agent

4\. notification-agent



Reviewer agents:

1\. api-compliance-reviewer

2\. security-reviewer

3\. reliability-reviewer

4\. test-coverage-reviewer

5\. product-ux-reviewer



\## Agent hierarchy



Anish manages the Head Agent.

The Head Agent manages the operational agents.

Reviewer agents audit the system but do not run the normal workflow.



Hierarchy:



Anish / Human Owner

└── deedy-watch-lead

&#x20;   ├── x-monitoring-agent

&#x20;   ├── dedupe-state-agent

&#x20;   ├── classification-agent

&#x20;   └── notification-agent



Reviewer Council:

&#x20;   ├── api-compliance-reviewer

&#x20;   ├── security-reviewer

&#x20;   ├── reliability-reviewer

&#x20;   ├── test-coverage-reviewer

&#x20;   └── product-ux-reviewer



\## Runtime workflow



1\. Scheduler starts run.

2\. Head Agent loads approved policy.

3\. X Monitoring Agent fetches latest posts from @deedydas.

4\. Dedupe Agent removes already-seen posts.

5\. Classification Agent tags new posts.

6\. Notification Agent sends email immediately.

7\. State Agent marks post as notified.

8\. Oversight/Audit layer logs the run.

9\. If abnormal behavior occurs, Head Agent escalates to Anish.



\## Core architecture



Implement these layers:



1\. Source adapter

&#x20;  - XSource

&#x20;  - Optional ApprovedProviderSource



2\. Normalization layer

&#x20;  Convert each X post into a `DetectedPost` model:

&#x20;  - source

&#x20;  - account\_handle

&#x20;  - author\_id

&#x20;  - post\_id

&#x20;  - text

&#x20;  - url

&#x20;  - created\_at

&#x20;  - post\_type

&#x20;  - public\_metrics

&#x20;  - entities

&#x20;  - raw\_payload\_hash

&#x20;  - raw\_payload\_json



3\. Deduplication/state layer

&#x20;  Store seen posts in SQLite.

&#x20;  Use source + post\_id as the primary dedupe key.

&#x20;  Never notify twice for the same post.



4\. Classification layer

&#x20;  Classify posts into:

&#x20;  - ai

&#x20;  - startups

&#x20;  - venture\_capital

&#x20;  - career

&#x20;  - immigration

&#x20;  - india

&#x20;  - tech

&#x20;  - personal

&#x20;  - other



&#x20;  Also classify signal:

&#x20;  - high

&#x20;  - normal

&#x20;  - low



&#x20;  Use deterministic rules first.

&#x20;  Optional LLM classification can be added later but should be disabled by default.



5\. Notification layer

&#x20;  Primary:

&#x20;  - email SMTP



&#x20;  Fallback:

&#x20;  - console output for dry-run mode or missing SMTP credentials



&#x20;  Optional future:

&#x20;  - Discord webhook

&#x20;  - Telegram bot

&#x20;  - Slack webhook



6\. Oversight/audit layer

&#x20;  Track:

&#x20;  - run timestamp

&#x20;  - posts fetched

&#x20;  - new posts detected

&#x20;  - emails sent

&#x20;  - duplicates skipped

&#x20;  - errors

&#x20;  - rate-limit warnings

&#x20;  - config changes

&#x20;  - suspicious events



7\. Scheduler/deployment

&#x20;  Provide:

&#x20;  - CLI command for one-time check

&#x20;  - GitHub Actions hourly workflow

&#x20;  - Dockerfile

&#x20;  - `.env.example`

&#x20;  - README setup instructions



\## CLI requirements



Implement:



```bash

python -m deedy\_monitor check --once

python -m deedy\_monitor check --dry-run

python -m deedy\_monitor check --include-replies

python -m deedy\_monitor check --include-reposts

python -m deedy\_monitor latest

python -m deedy\_monitor test-notification

python -m deedy\_monitor audit latest

python -m deedy\_monitor audit summary

