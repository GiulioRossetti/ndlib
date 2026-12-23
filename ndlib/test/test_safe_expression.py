import unittest

from ndlib.dashboard.server import generate_custom_model_class
from ndlib.models.compartments.safe_expression import UnsafeExpressionError, evaluate
from ndlib.parser.ExperimentParser import ExperimentParser


class SafeExpressionTest(unittest.TestCase):

    def test_legitimate_expressions(self):
        context = {"opinion": 0.2, "neighbor_mean": 0.8, "neighbor_values": [0.1, 0.9]}
        self.assertAlmostEqual(evaluate("clamp(opinion + 0.5 * (neighbor_mean - opinion), 0, 1)", context), 0.5)
        self.assertEqual(evaluate("sum(v > 0.5 for v in neighbor_values)", context), 1)

    def test_escapes_are_rejected(self):
        for expression in ("().__class__", "__import__('os')", "np.load('f')", "open('f')", "graph.nodes"):
            with self.assertRaises(UnsafeExpressionError):
                evaluate(expression, {"graph": None})

    def test_update_is_rejected_at_parse_time(self):
        parser = ExperimentParser()
        parser.set_query("MODEL M\nTYPE CONTINUOUS_OPINION\nUPDATE opinion = ().__class__\n")
        self.assertRaises(ValueError, parser.parse)

    def test_network_type_must_be_a_generator(self):
        parser = ExperimentParser()
        parser.set_query(
            "CREATE_NETWORK g\nTYPE utils.backends.os.system\nPARAM command 'true'\n"
            "MODEL M\nINITIALIZE\nEXECUTE M ON g FOR 1\n"
        )
        with self.assertRaisesRegex(ValueError, "unknown graph type"):
            parser.parse()

    def test_generated_code_rejects_injected_names(self):
        model = {"name": "M", "compartments": [{"name": "x = 1; y", "type": "NodeStochastic", "params": {}}]}
        self.assertRaises(ValueError, generate_custom_model_class, model)


if __name__ == "__main__":
    unittest.main()
