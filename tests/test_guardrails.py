"""Task 2.1: PII and advisory-leakage guardrails. Offline."""

import json
import unittest

from src.common.config import get_settings
from src.rag.guardrails import check_advisory_leakage, check_pii


class PiiTests(unittest.TestCase):
    def test_sensitive_values_are_blocked_with_a_category(self) -> None:
        cases = {
            "my PAN is ABCDE1234F": "pan",
            "pan abcde1234f please": "pan",
            "Aadhaar 2345 6789 0123": "aadhaar",
            "aadhaar 234567890123": "aadhaar",
            "mail me at someone@example.com": "email",
            "call 9876543210": "phone",
            "my number is +91 98765 43210": "phone",
            "folio number 12345678": "account",
            "account no: 123456789012": "account",
            "A/c 00112233445": "account",
            "my OTP is 482913": "otp",
            "482913 is the one time password": "otp",
        }
        for text, category in cases.items():
            with self.subTest(text=text):
                result = check_pii(text)
                self.assertTrue(result.blocked)
                self.assertEqual(result.category, category)

    def test_result_never_carries_the_matched_value(self) -> None:
        text = "my PAN is ABCDE1234F and mobile 9876543210"
        result = check_pii(text)
        for secret in ("ABCDE1234F", "9876543210"):
            self.assertNotIn(secret, repr(result))
            self.assertNotIn(secret, str(result.category))

    def test_scheme_facts_do_not_trip_the_detectors(self) -> None:
        safe = [
            "Min. for SIP: ₹100.",
            "Expense ratio: 0.59% (Exclusive of GST & statutory charges)",
            "Exit load of 1% if redeemed within 1 year.",
            "Benchmark: Nifty 100 Total Return Index",
            "returns exceeding Rs 1.25 lakh in a financial year",
            "up to ₹1.5 lakh in ELSS",
            "Minimum lumpsum investment: ₹5,000.",
            "Stamp duty on investment: 0.005% (from July 1st, 2020).",
            "What is the expense ratio of HDFC Mid Cap Fund Direct Growth?",
            "Nifty 500 Multicap 50:25:25 Total Return Index",
            "Consolidated Account Statement",
            # Published Groww scheme contacts — not user PII.
            "RTA email: enq_h@camsonline.com.",
            "Registrar & Transfer Agent: Cams. RTA email: enq_h@camsonline.com.",
            'AMC contact: Phone 022 – 66316333; E-mail shareholders.relations@hdfcfund.com; "HDFC House".',
            "Cams; enq_h@camsonline.com",
        ]
        for text in safe:
            with self.subTest(text=text):
                self.assertFalse(check_pii(text).blocked)

    def test_user_email_still_blocked_alongside_scheme_contact(self) -> None:
        text = "mail enq_h@camsonline.com and also someone@example.com"
        result = check_pii(text)
        self.assertTrue(result.blocked)
        self.assertEqual(result.category, "email")
        self.assertNotIn("someone@example.com", repr(result))


class LeakageTests(unittest.TestCase):
    def test_advice_wording_is_caught(self) -> None:
        phrases = [
            "I recommend this fund",
            "You should buy it",
            "It is better than the other",
            "This is the best fund",
            "You should invest in it",
            "invest in the best option",
            "a higher return is likely",
            "it can outperform the index",
            "buy now",
            "a good buy",
        ]
        for text in phrases:
            with self.subTest(text=text):
                self.assertTrue(check_advisory_leakage(text).blocked)

    def test_bare_invest_in_is_allowed(self) -> None:
        self.assertFalse(check_advisory_leakage("How to Invest in Mutual Funds").blocked)

    def test_every_indexed_chunk_passes_both_checks(self) -> None:
        path = get_settings().structured_dir / "chunks.json"
        chunks = json.loads(path.read_text(encoding="utf-8"))
        # Groww-only index: 17 fact atoms × 10 schemes.
        self.assertEqual(len(chunks), 170)
        for chunk in chunks:
            for key in ("content", "embed_text"):
                with self.subTest(chunk=chunk["chunk_id"], field=key):
                    self.assertFalse(
                        check_pii(chunk[key]).blocked,
                        msg=f"user-PII false positive on {chunk['chunk_id']}.{key}",
                    )
                    self.assertFalse(
                        check_advisory_leakage(chunk[key]).blocked,
                        msg=f"advisory leakage hit on {chunk['chunk_id']}.{key}",
                    )


if __name__ == "__main__":
    unittest.main()
