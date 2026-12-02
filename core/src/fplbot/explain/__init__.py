"""Everything about Claude (spec 43, "/why and Claude"): the one Claude client.

- ``api.py``: the boundary (``ClaudeApi``: one request in, one reply out).
- ``live.py``: its live adapter, the only module that imports the Anthropic SDK (ruff enforces
  it). ``fake.py``: the scriptable stand-in for tests.
- ``claude.py``: ``Claude``, what the rest of the bot calls: off without a key or past the
  month's token ceiling, 20 seconds a call, no retry, tokens counted, strict output.
- ``why.py``: the ``/why`` prompt; ``guard.py``: the numbers guard on its answer.

Claude is always optional. Prompts and replies are never logged, only counts and token totals,
and no prompt carries a Member identifier, a team name or a chat ID.
"""
