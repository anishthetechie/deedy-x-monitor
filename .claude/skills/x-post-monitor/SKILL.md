\---

name: x-post-monitor

description: Build, debug, or review a compliant X/Twitter post monitoring agent that detects new posts from configured accounts and sends deduped immediate email notifications with audit logging.

allowed-tools:

&#x20; - Read

&#x20; - Write

&#x20; - Edit

&#x20; - Bash

&#x20; - Grep

&#x20; - Glob

\---



\# X Post Monitor Skill



Use this skill whenever the user asks to build, modify, debug, audit, or review the Deedy Das X post monitoring agent.



\## Mission



Build a reliable monitoring agent that detects new posts from @deedydas on X and emails Anish at `anish.lotake@utexas.edu` without duplicate alerts.



\## FOR



This skill is for:

\- Building the Deedy X monitor

\- Debugging the X API adapter

\- Debugging email notifications

\- Adding tests

\- Improving dedupe/classifier logic

\- Running reviewer agents

\- Adding audit logging

\- Adding scheduler/deployment support



\## NOT FOR



This skill is not for:

\- Scraping X

\- Browser automation

\- Login-cookie workflows

\- Buying API plans

\- Changing external accounts

\- Storing credentials in code

\- Disabling dedupe

\- Sending to non-approved recipients without approval



\## Compliance rules



Use:

\- Official X API

\- Approved third-party API providers configured by the user

\- User-provided webhook/input feeds



Do not use:

\- Web scraping

\- Browser automation

\- Login cookies

\- Unofficial scraping libraries

\- Rate-limit bypassing

\- Credential sharing

\- Token logging



If API credentials are missing, return a helpful message and continue in fixture/dry-run mode where possible.



\## Human oversight model



Do not require human approval before every normal email.



The system uses:

\- Pre-approval for policy/configuration

\- Immediate auto-send for valid unseen posts

\- Post-action audit logs and anomaly alerts



Human approval is required for:

\- First activation of real email sending

\- Changing EMAIL\_TO

\- Changing SMTP credentials

\- Changing monitored account

\- Enabling replies/reposts

\- Disabling dedupe

\- Deleting state

\- Changing source provider

\- Changing rate limits

\- Paid services



Human approval is not required for:

\- Fetching @deedydas posts

\- Dedupe checks

\- Deterministic classification

\- Sending email for a valid unseen @deedydas post

\- Writing audit logs



\## Required workflow



When invoked:



1\. Read `CONSTITUTION.md`.

2\. Read `CLAUDE.md`.

3\. Inspect the repository.

4\. Check whether required files exist.

5\. Implement the smallest useful slice.

6\. Add or update tests.

7\. Run pytest.

8\. Run ruff.

9\. Summarize changes, credentials needed, test/lint results, and the next recommended prompt.



\## Agent dispatch matrix



Use these agents:



\- deedy-watch-lead:

&#x20; Overall coordinator and final decision-maker.



\- x-monitoring-agent:

&#x20; X API fetching, user ID resolution, post normalization.



\- dedupe-state-agent:

&#x20; SQLite state, duplicate prevention, notified status.



\- classification-agent:

&#x20; Tags, signal level, why-it-matters explanation.



\- notification-agent:

&#x20; Email formatting, SMTP sending, console fallback.



Use reviewer agents for audits:

\- api-compliance-reviewer

\- security-reviewer

\- reliability-reviewer

\- test-coverage-reviewer

\- product-ux-reviewer



\## Source adapter behavior



The X source adapter must:



\- Fetch latest posts from the configured user.

\- Prefer user ID over username once resolved.

\- Support pagination if needed.

\- Support `since\_id` or equivalent latest-seen tracking.

\- Exclude replies by default.

\- Exclude reposts by default.

\- Include quote posts by default.

\- Normalize all posts into a `DetectedPost` model.

\- Handle rate limits, timeouts, and API errors.

\- Never notify directly.



\## DetectedPost model



Use a model with fields similar to:



```python

class DetectedPost(BaseModel):

&#x20;   source: str

&#x20;   account\_handle: str

&#x20;   author\_id: str | None

&#x20;   post\_id: str

&#x20;   text: str

&#x20;   url: str

&#x20;   created\_at: datetime

&#x20;   post\_type: Literal\["original", "reply", "repost", "quote", "unknown"]

&#x20;   tags: list\[str] = \[]

&#x20;   signal: Literal\["high", "normal", "low"] = "normal"

&#x20;   why\_it\_matters: str | None = None

&#x20;   public\_metrics: dict\[str, Any] = {}

&#x20;   entities: dict\[str, Any] = {}

&#x20;   raw\_payload\_hash: str

&#x20;   raw\_payload\_json: dict\[str, Any]

