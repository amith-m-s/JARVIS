import math
import unittest
from datetime import datetime, timezone
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from jarvis.utils.parser import normalize_text, extract_city, looks_like_math, extract_expression
from jarvis.tools.calculator import CalculatorTool
from jarvis.tools.time_tool import TimeTool
from jarvis.tools.system import SystemTool
from jarvis.core.memory import Memory
from jarvis.core.intent import match_intent


class TestJarvisParser(unittest.TestCase):
    def test_normalize_text(self):
        self.assertEqual(normalize_text("hey jarvis, do something"), "do something")
        self.assertEqual(normalize_text("jarvis: check weather"), "check weather")
        self.assertEqual(normalize_text("please open google"), "open google")
        self.assertEqual(normalize_text("   "), "")
        self.assertEqual(normalize_text(None), "")
        self.assertEqual(normalize_text("A" * 1200), "a" * 1000)

    def test_extract_city(self):
        self.assertEqual(extract_city("weather in Tokyo"), "tokyo")
        self.assertEqual(extract_city("forecast for New York"), "new york")
        self.assertEqual(extract_city("climate of Paris"), "paris")
        self.assertEqual(extract_city("temperature in Cape Town"), "cape town")
        self.assertEqual(extract_city("random text"), "random text")
        self.assertEqual(extract_city("random text that has many words"), None)

    def test_looks_like_math(self):
        self.assertTrue(looks_like_math("2+2"))
        self.assertTrue(looks_like_math("sqrt(16)"))
        self.assertTrue(looks_like_math("calculate sin(pi/2)"))
        self.assertTrue(looks_like_math("factorial(5)"))
        self.assertTrue(looks_like_math("cbrt(-8)"))
        self.assertTrue(looks_like_math("asin(1)"))
        self.assertTrue(looks_like_math("tau * 2"))
        self.assertFalse(looks_like_math("what is the weather in Tokyo"))

    def test_extract_expression(self):
        self.assertEqual(extract_expression("calculate 2+2"), "2+2")
        self.assertEqual(extract_expression("solve sin(pi/2)"), "sin(pi/2)")
        self.assertEqual(extract_expression("calculate factorial(5)"), "factorial(5)")
        self.assertEqual(extract_expression("calculate cbrt(-8)"), "cbrt(-8)")
        self.assertEqual(extract_expression("random text"), "")


class TestJarvisTools(unittest.TestCase):
    def setUp(self):
        self.memory = Memory()

    def test_calculator_tool(self):
        calc = CalculatorTool()
        # Basic arithmetic
        res = calc.execute({"input": "2+2", "memory": self.memory})
        self.assertEqual(res.text, "4")
        # Functions and constants
        res = calc.execute({"input": "sqrt(25)", "memory": self.memory})
        self.assertEqual(res.text, "5")
        res = calc.execute({"input": "sin(pi/2)", "memory": self.memory})
        self.assertEqual(res.text, "1")
        # Cube roots must remain real for negative inputs.
        res = calc.execute({"input": "cbrt(-8)", "memory": self.memory})
        self.assertEqual(res.text, "-2")
        res = calc.execute({"input": "cbrt(27)", "memory": self.memory})
        self.assertAlmostEqual(float(res.text), 3.0)
        # Error cases
        res = calc.execute({"input": "unknown(25)", "memory": self.memory})
        self.assertEqual(res.text, "That does not look like a math expression.")
        res = calc.execute({"input": "1/0", "memory": self.memory})
        self.assertEqual(res.text, "Division by zero is not allowed.")

    def test_calculator_rejects_excessive_exponents(self):
        calc = CalculatorTool()

        result = calc.execute({"input": "2**1001", "memory": self.memory})
        self.assertEqual(result.text, "The number is too large.")

        # The inner power is rejected before it can become the outer exponent.
        result = calc.execute({"input": "10**1000**1000", "memory": self.memory})
        self.assertEqual(result.text, "The number is too large.")

        # Each operand is allowed, but their product exceeds the integer bit budget.
        result = calc.execute({
            "input": "10**1000 * 10**1000",
            "memory": self.memory,
        })
        self.assertEqual(result.text, "The number is too large.")

    def test_calculator_preserves_reasonable_large_integer_results(self):
        result = CalculatorTool().execute({
            "input": "2**100",
            "memory": self.memory,
        })

        self.assertEqual(result.text, str(2**100))

    def test_calculator_rejects_expressions_with_too_many_ast_nodes(self):
        expression = " + ".join(["1"] * 30)
        result = CalculatorTool().execute({
            "input": expression,
            "memory": self.memory,
        })

        self.assertEqual(result.text, "The expression is too complex.")

    def test_calculator_rejects_excessive_ast_depth(self):
        expression = "+" * 20 + "1"
        result = CalculatorTool().execute({
            "input": expression,
            "memory": self.memory,
        })

        self.assertEqual(result.text, "The expression is too complex.")

    def test_calculator_accepts_factorial_within_integer_budget(self):
        result = CalculatorTool().execute({
            "input": "factorial(536)",
            "memory": self.memory,
        })

        expected = str(math.factorial(536))
        self.assertEqual(result.text, expected)
        self.assertLessEqual(math.factorial(536).bit_length(), 4096)

    def test_calculator_rejects_factorial_above_budget_before_evaluation(self):
        with patch("jarvis.tools.calculator.math.factorial") as factorial:
            result = CalculatorTool().execute({
                "input": "factorial(537)",
                "memory": self.memory,
            })

        self.assertEqual(result.text, "The number is too large.")
        factorial.assert_not_called()

    def test_calculator_rejects_unbounded_factorial_arguments_before_evaluation(self):
        with patch("jarvis.tools.calculator.math.factorial") as factorial:
            result = CalculatorTool().execute({
                "input": "factorial(999999999)",
                "memory": self.memory,
            })

        self.assertEqual(result.text, "The number is too large.")
        factorial.assert_not_called()

    def test_calculator_rejects_negative_and_non_integer_factorial_arguments(self):
        calc = CalculatorTool()

        negative = calc.execute({
            "input": "factorial(-1)",
            "memory": self.memory,
        })
        fractional = calc.execute({
            "input": "factorial(5.5)",
            "memory": self.memory,
        })

        self.assertEqual(negative.text, "I could not calculate that.")
        self.assertEqual(fractional.text, "I could not calculate that.")

    def test_time_tool(self):
        time_tool = TimeTool()
        # Single timezone query
        res = time_tool.execute({"input": "time in New York", "memory": self.memory})
        self.assertIn("America/New_York", res.text)

        # Time difference query
        res = time_tool.execute({"input": "time difference between Tokyo and New York", "memory": self.memory})
        self.assertIn("Tokyo is ", res.text)
        self.assertIn(" ahead of New York", res.text)

    def test_time_difference_accounts_for_daylight_saving_time(self):
        cases = (
            (datetime(2026, 1, 15, 12, tzinfo=timezone.utc), "14 hours"),
            (datetime(2026, 7, 15, 12, tzinfo=timezone.utc), "13 hours"),
        )

        for instant, expected_difference in cases:
            with self.subTest(expected_difference=expected_difference):
                with patch("jarvis.tools.time_tool.datetime") as mocked_datetime:
                    mocked_datetime.now.return_value = instant
                    result = TimeTool().execute({
                        "input": "time difference between Tokyo and New York",
                        "memory": self.memory,
                    })

                self.assertIn(
                    f"Tokyo is {expected_difference} ahead of New York",
                    result.text,
                )

    def test_time_tool_accepts_hyphenated_iana_timezone(self):
        result = TimeTool().execute({
            "input": "time in America/Port-au-Prince",
            "memory": self.memory,
        })

        self.assertIn("Timezone: America/Port-au-Prince", result.text)

    def test_time_difference_accepts_etc_gmt_sign_suffixes(self):
        result = TimeTool().execute({
            "input": "time difference between Etc/GMT+5 and Etc/GMT-3",
            "memory": self.memory,
        })

        self.assertIn("8 hours behind", result.text)

    def test_time_difference_mixes_literal_timezone_and_city_alias(self):
        result = TimeTool().execute({
            "input": "time difference between America/Port-au-Prince and Tokyo",
            "memory": self.memory,
        })

        self.assertIn("America/Port-Au-Prince is ", result.text)
        self.assertIn(" Tokyo (", result.text)

    def test_system_tool(self):
        system = SystemTool()
        # Hardware stats query
        res = system.execute({"input": "cpu usage", "memory": self.memory})
        self.assertIn("System Status:", res.text)
        self.assertIn("CPU Usage:", res.text)
        self.assertIn("RAM Usage:", res.text)

    def test_system_stats_uses_platform_root_for_disk_usage(self):
        disk = SimpleNamespace(total=10 * 1024**3, used=4 * 1024**3, percent=40)
        memory = SimpleNamespace(total=8 * 1024**3, used=2 * 1024**3, percent=25)
        disk_usage = Mock(return_value=disk)
        fake_psutil = SimpleNamespace(
            cpu_percent=Mock(return_value=12.5),
            virtual_memory=Mock(return_value=memory),
            disk_usage=disk_usage,
        )

        with (
            patch.dict(sys.modules, {"psutil": fake_psutil}),
            patch("jarvis.tools.system.platform.system", return_value="Linux"),
            patch("jarvis.tools.system.os.path.abspath", return_value="/"),
        ):
            result = SystemTool().execute({"input": "cpu usage", "memory": self.memory})

        disk_usage.assert_called_once_with("/")
        self.assertIn("Disk (/): 40%", result.text)


class TestJarvisIntent(unittest.TestCase):
    def test_match_intent(self):
        # Verify that "instagram" does not trigger "system" intent due to "ram" substring matching
        self.assertEqual(match_intent("what is instagram"), "knowledge")
        self.assertEqual(match_intent("samsung"), "knowledge")

        # Verify valid system triggers match correctly
        self.assertEqual(match_intent("cpu usage"), "system")
        self.assertEqual(match_intent("ram status"), "system")
        self.assertEqual(match_intent("system stats"), "system")


if __name__ == "__main__":
    unittest.main()
