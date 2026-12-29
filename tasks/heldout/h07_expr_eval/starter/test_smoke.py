import unittest

from expr_eval import evaluate_expr


class TestExprEvalSmoke(unittest.TestCase):
    def test_arithmetic(self) -> None:
        self.assertEqual(evaluate_expr("2 + 3 * 4"), 14)


if __name__ == "__main__":
    unittest.main()
