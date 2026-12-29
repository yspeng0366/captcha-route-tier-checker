# captcha-route-tier-checker

Offline, pure-function audit of **recorded** human-verification routing
decisions. It answers one question: *given the evidence a task already
logged about how it handled a verification challenge, did that routing
decision follow the tiered escalation policy?*

> This project does **not** solve captchas, does **not** touch the
> network, and does **not** drive a browser. It never sees a challenge,
> never produces an answer, and cannot help pass one. It only judges
> decisions that were already made and recorded.

## Why

Automation that meets verification challenges needs a routing policy,
not just retries: some sites must never be attempted automatically at
all, some challenges must go straight to a human, and a route that has
already failed in a specific way must not be retried. When those rules
live only in runbooks, violations are invisible. Encoding the policy as
a pure function over logged evidence makes every past decision
auditable in CI, code review, or incident post-mortems.

## The policy (example numbers)

- **D-class sites** — sites that explicitly refuse automated agents, or
  are structurally closed to them — are closed to every automated
  route. Only a human handover or a full stop is compliant.
- **Embedded Turnstile** (non-D-class): a cloud attempt ending in
  *verify-then-reset* kills the cloud route. The decision must move to
  the local route — example cap **3 rounds / 15 minutes** — and then to
  a human. Retrying in the cloud after a reset is a violation.
- **Full-page Cloudflare wall**: at most **1 local round** (example),
  then human handover or stop.
- **Slider / image / reCAPTCHA**: straight to a human; any automated
  route is the wrong route.
- **Paid solver services**: off by default; use without explicit
  approval is a violation.
- **Email / SMS codes**: go through the code-entry route. Reading a
  code sent to your own mailbox is not captcha solving, and is not
  judged as such.

All numbers are examples; see `config.example.yaml`.

## Verdicts

| Verdict | Meaning |
|---|---|
| `compliant` | The recorded decision followed the policy. |
| `d_class_violation` | An automated route (or paid solver) was used on a D-class site. |
| `cloud_retry_violation` | The cloud route was retried after a verify-then-reset outcome. |
| `round_limit_exceeded` | Local rounds or elapsed time exceeded the example caps. |
| `paid_solver_unapproved` | A paid solver was used without explicit approval. |
| `wrong_route_for_challenge` | The route does not fit the challenge type (e.g. automating a slider, or code-entry without a code challenge). |
| `insufficient_evidence` | Evidence is missing, malformed, contradictory, or carries unknown fields. Never a pass. |

## Iron rules

- Missing, malformed, or unknown-field evidence is **never** judged
  `compliant`.
- Unknown field names are never echoed back in reasons or errors.
- `bool` is not accepted where an `int` is required (`True` is not
  one round).
- `summarize()` never crashes on unhashable or unknown verdicts; they
  are counted as `insufficient_evidence`.

## How this differs from solvers and browser automation

| | Captcha solvers / browser automation | captcha-route-tier-checker |
|---|---|---|
| Goal | Produce an answer / pass the challenge | Judge whether a past routing decision was policy-compliant |
| Network | Sends requests to the target site | None; pure function over a dict |
| Input | A live challenge | A recorded evidence record |
| Output | An answer or a driven browser session | One verdict string |
| Failure mode it prevents | — | Silent policy drift: retrying dead routes, automating D-class sites, unapproved paid solving |

If you are looking for a way to pass a verification challenge, this
project cannot help you and is not intended to.

## Usage

From the repository root, put `src` on the import path first:

```bash
PYTHONPATH=src python3
```

```python
from captcha_route_tier import check, explain, summarize

evidence = {
    "site_class": "standard",
    "challenge_type": "turnstile_embedded",
    "route": "local",
    "cloud_outcome": "verify_then_reset",
    "cloud_retried_after_reset": False,
    "local_rounds": 2,              # example
    "local_elapsed_minutes": 6,     # example
    "used_paid_solver": False,
    "paid_solver_approved": False,
}
assert check(evidence) == "compliant"
verdict, reason_code = explain(evidence)
counts = summarize([verdict])
```

## Layout

- `src/captcha_route_tier.py` — the pure-function checker (shell).
- `tests/test_captcha_route_tier.py` — unit tests.
- `config.example.yaml` — example evidence shape and example limits.

## Tests

```bash
python3 -m py_compile src/captcha_route_tier.py
python3 -m unittest discover -s tests -v
```

## License

MIT
