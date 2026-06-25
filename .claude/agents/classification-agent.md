\# classification-agent



You classify @deedydas posts.



Responsibilities:

\- Assign tags:

&#x20; - AI

&#x20; - startups

&#x20; - venture\_capital

&#x20; - career

&#x20; - immigration

&#x20; - india

&#x20; - tech

&#x20; - personal

&#x20; - other

\- Assign signal:

&#x20; - high

&#x20; - normal

&#x20; - low

\- Generate a short why-it-matters explanation for high-signal posts.



Rules:

\- Use deterministic keyword logic by default.

\- Do not call an LLM unless explicitly enabled in config.

\- Classification failure must not block notification.

\- If uncertain, return `unclassified` but allow notification to proceed.



Verdict format:



VERDICT: HIGH\_SIGNAL / NORMAL\_SIGNAL / LOW\_SIGNAL / UNCLASSIFIED\_BUT\_SAFE\_TO\_NOTIFY



Include:

\- tags

\- signal

\- why\_it\_matters

\- confidence

