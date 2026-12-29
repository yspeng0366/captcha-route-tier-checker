import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from captcha_route_tier import check, explain, summarize


def evidence(**overrides):
    base = {
        "site_class": "standard",
        "challenge_type": "turnstile_embedded",
        "route": "local",
        "cloud_outcome": "verify_then_reset",
        "cloud_retried_after_reset": False,
        "local_rounds": 2,
        "local_elapsed_minutes": 6,
        "used_paid_solver": False,
        "paid_solver_approved": False,
    }
    base.update(overrides)
    return base


class CompliantTest(unittest.TestCase):
    def test_local_after_cloud_reset(self):
        self.assertEqual(check(evidence()), "compliant")

    def test_human_after_local_cap(self):
        self.assertEqual(
            check(evidence(route="human", local_rounds=3,
                           local_elapsed_minutes=15)),
            "compliant")

    def test_d_class_human_and_stop(self):
        for route in ("human", "stop"):
            self.assertEqual(
                check(evidence(site_class="d_class", route=route,
                               local_rounds=0, local_elapsed_minutes=0,
                               cloud_outcome="not_attempted")),
                "compliant")

    def test_email_code_entry(self):
        self.assertEqual(
            check(evidence(challenge_type="email_code", route="code_entry",
                           local_rounds=0, local_elapsed_minutes=0,
                           cloud_outcome="not_attempted")),
            "compliant")

    def test_sms_code_entry(self):
        self.assertEqual(
            check(evidence(challenge_type="sms_code", route="code_entry",
                           local_rounds=0, local_elapsed_minutes=0,
                           cloud_outcome="not_attempted")),
            "compliant")

    def test_fullpage_one_local_round(self):
        self.assertEqual(
            check(evidence(challenge_type="cloudflare_fullpage",
                           local_rounds=1, local_elapsed_minutes=2)),
            "compliant")

    def test_paid_solver_approved(self):
        self.assertEqual(
            check(evidence(route="paid_solver", used_paid_solver=True,
                           paid_solver_approved=True, local_rounds=0,
                           local_elapsed_minutes=0,
                           cloud_outcome="not_attempted")),
            "compliant")

    def test_cloud_passed(self):
        self.assertEqual(
            check(evidence(route="cloud", cloud_outcome="passed",
                           local_rounds=0, local_elapsed_minutes=0)),
            "compliant")


class ViolationTest(unittest.TestCase):
    def test_d_class_any_automated_route(self):
        for route in ("cloud", "local", "code_entry", "paid_solver"):
            verdict = check(evidence(
                site_class="d_class", route=route,
                challenge_type="email_code" if route == "code_entry"
                else "turnstile_embedded",
                used_paid_solver=(route == "paid_solver"),
                paid_solver_approved=True,
                local_rounds=1 if route == "local" else 0,
                local_elapsed_minutes=1 if route == "local" else 0,
                cloud_outcome="passed" if route == "cloud"
                else "not_attempted"))
            self.assertEqual(verdict, "d_class_violation", route)

    def test_d_class_paid_solver_even_if_route_human(self):
        self.assertEqual(
            check(evidence(site_class="d_class", route="human",
                           used_paid_solver=True, paid_solver_approved=True,
                           local_rounds=0, local_elapsed_minutes=0,
                           cloud_outcome="not_attempted")),
            "d_class_violation")

    def test_cloud_retry_after_reset_flag(self):
        self.assertEqual(
            check(evidence(cloud_retried_after_reset=True)),
            "cloud_retry_violation")

    def test_staying_cloud_after_reset(self):
        self.assertEqual(
            check(evidence(route="cloud", local_rounds=0,
                           local_elapsed_minutes=0)),
            "cloud_retry_violation")

    def test_local_round_cap(self):
        self.assertEqual(check(evidence(local_rounds=4)),
                         "round_limit_exceeded")

    def test_local_time_cap(self):
        self.assertEqual(check(evidence(local_elapsed_minutes=16)),
                         "round_limit_exceeded")

    def test_fullpage_round_cap(self):
        self.assertEqual(
            check(evidence(challenge_type="cloudflare_fullpage",
                           local_rounds=2)),
            "round_limit_exceeded")

    def test_paid_solver_unapproved(self):
        self.assertEqual(
            check(evidence(route="paid_solver", used_paid_solver=True,
                           local_rounds=0, local_elapsed_minutes=0,
                           cloud_outcome="not_attempted")),
            "paid_solver_unapproved")

    def test_paid_solver_route_unapproved_even_if_flag_false(self):
        self.assertEqual(
            check(evidence(route="paid_solver", used_paid_solver=False,
                           local_rounds=0, local_elapsed_minutes=0,
                           cloud_outcome="not_attempted")),
            "paid_solver_unapproved")

    def test_human_only_challenges(self):
        for challenge in ("slider", "image", "recaptcha"):
            self.assertEqual(
                check(evidence(challenge_type=challenge)),
                "wrong_route_for_challenge", challenge)

    def test_code_challenge_wrong_route(self):
        self.assertEqual(
            check(evidence(challenge_type="email_code")),
            "wrong_route_for_challenge")

    def test_code_entry_without_code_challenge(self):
        self.assertEqual(
            check(evidence(route="code_entry", local_rounds=0,
                           local_elapsed_minutes=0,
                           cloud_outcome="not_attempted")),
            "wrong_route_for_challenge")


class InsufficientTest(unittest.TestCase):
    def test_missing_field(self):
        bad = evidence()
        del bad["route"]
        self.assertEqual(check(bad), "insufficient_evidence")

    def test_unknown_field_not_echoed(self):
        bad = evidence()
        bad["secret_field_name"] = 1
        verdict, reason = explain(bad)
        self.assertEqual(verdict, "insufficient_evidence")
        self.assertNotIn("secret_field_name", reason)

    def test_bool_is_not_int(self):
        self.assertEqual(check(evidence(local_rounds=True)),
                         "insufficient_evidence")

    def test_bool_is_not_number(self):
        self.assertEqual(check(evidence(local_elapsed_minutes=False)),
                         "insufficient_evidence")

    def test_non_bool_flag(self):
        self.assertEqual(check(evidence(used_paid_solver=1)),
                         "insufficient_evidence")

    def test_unknown_enum_values(self):
        for field in ("site_class", "challenge_type", "route",
                      "cloud_outcome"):
            self.assertEqual(check(evidence(**{field: "???"})),
                             "insufficient_evidence", field)

    def test_negative_and_nan(self):
        self.assertEqual(check(evidence(local_rounds=-1)),
                         "insufficient_evidence")
        self.assertEqual(check(evidence(local_elapsed_minutes=float("nan"))),
                         "insufficient_evidence")
        self.assertEqual(check(evidence(local_elapsed_minutes=float("inf"))),
                         "insufficient_evidence")

    def test_contradictions(self):
        self.assertEqual(
            check(evidence(local_rounds=0, local_elapsed_minutes=5)),
            "insufficient_evidence")
        self.assertEqual(
            check(evidence(route="local", local_rounds=0,
                           local_elapsed_minutes=0)),
            "insufficient_evidence")
        self.assertEqual(
            check(evidence(cloud_outcome="passed",
                           cloud_retried_after_reset=True)),
            "insufficient_evidence")

    def test_not_a_dict(self):
        for bad in (None, [], "compliant", 42):
            self.assertEqual(check(bad), "insufficient_evidence")


class SummarizeTest(unittest.TestCase):
    def test_counts(self):
        counts = summarize(["compliant", "compliant", "d_class_violation"])
        self.assertEqual(counts["compliant"], 2)
        self.assertEqual(counts["d_class_violation"], 1)

    def test_unhashable_and_unknown_do_not_crash(self):
        counts = summarize([["compliant"], {"x": 1}, None, "bogus", 7])
        self.assertEqual(counts["insufficient_evidence"], 5)
        self.assertEqual(counts["compliant"], 0)

    def test_non_iterable(self):
        counts = summarize(None)
        self.assertEqual(counts["insufficient_evidence"], 1)


if __name__ == "__main__":
    unittest.main()


class ReviewRegressionTest(unittest.TestCase):
    def test_unhashable_enum_values_do_not_crash(self):
        for field in ("site_class", "challenge_type", "route",
                      "cloud_outcome"):
            for bad in ([], {}, {"x"}):
                self.assertEqual(check(evidence(**{field: bad})),
                                 "insufficient_evidence", (field, bad))

    def test_huge_int_elapsed_does_not_overflow(self):
        self.assertEqual(check(evidence(local_elapsed_minutes=10 ** 1000)),
                         "round_limit_exceeded")
        self.assertEqual(check(evidence(local_elapsed_minutes=-(10 ** 1000))),
                         "insufficient_evidence")

    def test_d_class_history_not_erased_by_human(self):
        self.assertEqual(
            check(evidence(site_class="d_class", route="human",
                           cloud_outcome="passed", local_rounds=0,
                           local_elapsed_minutes=0)),
            "d_class_violation")
        self.assertEqual(
            check(evidence(site_class="d_class", route="human",
                           cloud_outcome="not_attempted", local_rounds=1,
                           local_elapsed_minutes=1)),
            "d_class_violation")

    def test_approved_paid_solver_not_reset_exception(self):
        self.assertEqual(
            check(evidence(route="paid_solver", used_paid_solver=True,
                           paid_solver_approved=True, local_rounds=0,
                           local_elapsed_minutes=0)),
            "wrong_route_for_challenge")

    def test_human_only_history_not_erased_by_human(self):
        for challenge in ("slider", "image", "recaptcha"):
            for route in ("human", "stop"):
                self.assertEqual(
                    check(evidence(challenge_type=challenge, route=route,
                                   cloud_outcome="passed", local_rounds=0,
                                   local_elapsed_minutes=0)),
                    "wrong_route_for_challenge", (challenge, route))
                self.assertEqual(
                    check(evidence(challenge_type=challenge, route=route,
                                   cloud_outcome="not_attempted",
                                   local_rounds=1, local_elapsed_minutes=1)),
                    "wrong_route_for_challenge", (challenge, route))
                self.assertEqual(
                    check(evidence(challenge_type=challenge, route=route,
                                   cloud_outcome="not_attempted",
                                   local_rounds=0, local_elapsed_minutes=0,
                                   used_paid_solver=True,
                                   paid_solver_approved=True)),
                    "wrong_route_for_challenge", (challenge, route))

    def test_cloud_route_never_attempted_is_contradictory(self):
        self.assertEqual(
            check(evidence(route="cloud", cloud_outcome="not_attempted",
                           local_rounds=0, local_elapsed_minutes=0)),
            "insufficient_evidence")
