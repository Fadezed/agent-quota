# Contributing

## A plan is missing or wrong

Run `agent-quota refresh` (`bin/agent-quota refresh` in a checkout) and open an issue with its output, the plan you pay for, and what the vendor's own page says. **Never paste a key, a cookie or a token.**

Most readers here were written without an account to try them on, so what helps most is the shape of the answer: the field names, with your numbers changed and names, emails and ids taken out.

## Adding a plan

1. `src/agent_quota/sources.py`: one function that reads, one `*_windows(d)` that turns the answer into rows, and a line in `CLIS` (the vendor's CLI) or `API` (a key).
2. `src/agent_quota/plans.py`: its name, colours and a free code point.
3. `assets/logos/<plan>.svg`, if there is one under a free licence, then `uv run --no-project --with fonttools python tools/build-logos.py`. Without it the name is written out.
4. `tests/test_agent_quota.py`: a recorded answer, and one that should fail.

What a reader may not do:

- open another program's credential file, keychain entry or browser cookies;
- ask for a login cookie, or call the vendor's web console;
- call a model, or anything else that uses up quota;
- pretend to be a browser or another client;
- send a key anywhere but to its own vendor.

Python 3.9, standard library only. `python3 -m unittest discover tests` has to pass.
