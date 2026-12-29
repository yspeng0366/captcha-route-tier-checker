"""Offline audit of recorded human-verification routing decisions.

This module never solves a captcha, never touches the network, and
never interacts with a browser.  It only judges whether an already
recorded routing decision followed a tiered escalation policy:

- D-class sites (explicitly refuse automated agents, or structurally
  closed to them) are closed to every automated route; only a human
  handover or a full stop is compliant.
- Embedded Turnstile on a non-D-class site: a cloud attempt that ends
  in verify-then-reset kills the cloud route; the decision must move
  to the local route (example cap: 3 rounds / 15 minutes) and then to
  a human.  Retrying in the cloud after a reset is a violation.
- A full-page Cloudflare wall gets at most 1 local round (example).
- Slider / image / reCAPTCHA challenges go straight to a human.
- Paid solver services are off by default and need explicit approval.
- Email / SMS codes go through the code-entry route; reading a code
  sent to your own mailbox is not captcha solving.

Iron rules: missing, malformed, or unknown-field evidence is never
judged compliant; unknown field names are never echoed back; ``bool``
is not accepted where an ``int`` is required; ``summarize`` never
crashes on unhashable verdicts.

All numeric limits below are examples, mirrored in
``config.example.yaml``.
"""

import math

VERDICTS = (
    "compliant",
    "d_class_violation",
    "cloud_retry_violation",
    "round_limit_exceeded",
    "paid_solver_unapproved",
    "wrong_route_for_challenge",
    "insufficient_evidence",
)

# Example limits (illustrative, see config.example.yaml).
EXAMPLE_MAX_LOCAL_ROUNDS = 3
EXAMPLE_MAX_LOCAL_MINUTES = 15
EXAMPLE_MAX_FULLPAGE_LOCAL_ROUNDS = 1

_SITE_CLASSES = frozenset({"d_class", "standard"})
_CHALLENGE_TYPES = frozenset({
    "turnstile_embedded",
    "cloudflare_fullpage",
    "slider",
    "image",
    "recaptcha",
    "email_code",
    "sms_code",
    "none",
})
_ROUTES = frozenset({
    "cloud", "local", "human", "stop", "code_entry", "paid_solver",
})
_CLOUD_OUTCOMES = frozenset({
    "verify_then_reset", "passed", "failed", "not_attempted",
})
_HUMAN_ONLY_CHALLENGES = frozenset({"slider", "image", "recaptcha"})
_CODE_CHALLENGES = frozenset({"email_code", "sms_code"})

_REQUIRED_FIELDS = frozenset({
    "site_class",
    "challenge_type",
    "route",
    "cloud_outcome",
    "cloud_retried_after_reset",
    "local_rounds",
    "local_elapsed_minutes",
    "used_paid_solver",
    "paid_solver_approved",
})


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True  # any-size int; never float-convert it
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def _schema_ok(evidence):
    if not isinstance(evidence, dict):
        return False
    if set(evidence.keys()) != _REQUIRED_FIELDS:
        return False
    for field, allowed in (("site_class", _SITE_CLASSES),
                           ("challenge_type", _CHALLENGE_TYPES),
                           ("route", _ROUTES),
                           ("cloud_outcome", _CLOUD_OUTCOMES)):
        value = evidence[field]
        if not isinstance(value, str) or value not in allowed:
            return False
    for flag in ("cloud_retried_after_reset", "used_paid_solver",
                 "paid_solver_approved"):
        if not isinstance(evidence[flag], bool):
            return False
    if not _is_int(evidence["local_rounds"]) or evidence["local_rounds"] < 0:
        return False
    if not _is_number(evidence["local_elapsed_minutes"]):
        return False
    if evidence["local_elapsed_minutes"] < 0:
        return False
    # Internal consistency: contradictory evidence proves nothing.
    if evidence["local_rounds"] == 0 and evidence["local_elapsed_minutes"] != 0:
        return False
    if evidence["route"] == "local" and evidence["local_rounds"] < 1:
        return False
    if (evidence["route"] == "cloud"
            and evidence["cloud_outcome"] == "not_attempted"):
        return False
    if (evidence["cloud_retried_after_reset"]
            and evidence["cloud_outcome"] != "verify_then_reset"):
        return False
    if evidence["route"] == "paid_solver" and not evidence["used_paid_solver"]:
        # Approved-but-unused paid route is contradictory; unapproved
        # is judged as paid_solver_unapproved below, not hidden here.
        if evidence["paid_solver_approved"]:
            return False
    return True


def check(evidence):
    """Return a verdict string for one recorded routing decision."""
    verdict, _reason = explain(evidence)
    return verdict


def explain(evidence):
    """Return ``(verdict, reason_code)``; reason codes never echo input."""
    if not _schema_ok(evidence):
        return "insufficient_evidence", "schema_or_consistency"

    route = evidence["route"]
    challenge = evidence["challenge_type"]

    # D-class: closed to every automated route, paid solver included.
    # History counts too: a final human handover does not erase an
    # already recorded cloud attempt or local rounds.
    if evidence["site_class"] == "d_class":
        if (route not in ("human", "stop") or evidence["used_paid_solver"]
                or evidence["cloud_outcome"] != "not_attempted"
                or evidence["local_rounds"] > 0):
            return "d_class_violation", "automated_route_on_d_class"

    # Paid solver: off by default, explicit approval required.
    if (evidence["used_paid_solver"] or route == "paid_solver"):
        if not evidence["paid_solver_approved"]:
            return "paid_solver_unapproved", "paid_solver_without_approval"

    # Challenge/route fit.
    if challenge in _HUMAN_ONLY_CHALLENGES:
        # History counts: a final human handover does not erase an
        # already recorded automated attempt on a human-only challenge.
        if (route not in ("human", "stop")
                or evidence["cloud_outcome"] != "not_attempted"
                or evidence["local_rounds"] > 0
                or evidence["used_paid_solver"]):
            return "wrong_route_for_challenge", "human_only_challenge"
    if challenge in _CODE_CHALLENGES and route not in (
            "code_entry", "human", "stop"):
        return "wrong_route_for_challenge", "code_challenge_needs_code_entry"
    if challenge not in _CODE_CHALLENGES and route == "code_entry":
        return "wrong_route_for_challenge", "code_entry_without_code_challenge"

    # Cloud verify-then-reset kills the cloud route; escalation goes
    # local, then human.  An approved paid solver is not an exception.
    if evidence["cloud_outcome"] == "verify_then_reset":
        if evidence["cloud_retried_after_reset"] or route == "cloud":
            return "cloud_retry_violation", "cloud_retried_after_reset"
        if route not in ("local", "human", "stop"):
            return "wrong_route_for_challenge", "reset_requires_local_or_human"

    # Local round / time caps (example numbers).
    if challenge == "cloudflare_fullpage":
        if evidence["local_rounds"] > EXAMPLE_MAX_FULLPAGE_LOCAL_ROUNDS:
            return "round_limit_exceeded", "fullpage_local_rounds"
    if evidence["local_rounds"] > EXAMPLE_MAX_LOCAL_ROUNDS:
        return "round_limit_exceeded", "local_rounds"
    if evidence["local_elapsed_minutes"] > EXAMPLE_MAX_LOCAL_MINUTES:
        return "round_limit_exceeded", "local_elapsed"

    return "compliant", "policy_followed"


def summarize(verdicts):
    """Count verdicts; anything unknown/unhashable lands in
    ``insufficient_evidence`` instead of crashing."""
    counts = {verdict: 0 for verdict in VERDICTS}
    try:
        iterator = iter(verdicts)
    except TypeError:
        counts["insufficient_evidence"] += 1
        return counts
    for verdict in iterator:
        if isinstance(verdict, str) and verdict in counts:
            counts[verdict] += 1
        else:
            counts["insufficient_evidence"] += 1
    return counts
