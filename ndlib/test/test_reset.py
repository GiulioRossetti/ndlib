import unittest
import warnings

import networkx as nx

import ndlib.models.ModelConfig as mc
import ndlib.models.epidemics as epd
import ndlib.models.opinions as opn


class ResetTest(unittest.TestCase):
    def test_reset_keeps_one_infected_for_small_fractions(self):
        g = nx.erdos_renyi_graph(10, 0.5, seed=1)
        model = epd.SIRModel(g)
        config = mc.Configuration()
        config.add_model_parameter("beta", 0.5)
        config.add_model_parameter("gamma", 0.1)
        config.add_model_parameter("fraction_infected", 0.05)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.set_initial_status(config)
        self.assertEqual(list(model.status.values()).count(1), 1)

        model.reset()
        self.assertEqual(list(model.status.values()).count(1), 1)

    def test_reset_restores_given_infected_nodes(self):
        # the voter model updates its status in place
        g = nx.complete_graph(20)
        model = opn.VoterModel(g, seed=0)
        config = mc.Configuration()
        config.add_model_initial_configuration("Infected", [0, 1, 2, 3, 4])
        model.set_initial_status(config)
        start = dict(model.status)

        model.iteration_bunch(300)
        self.assertNotEqual(model.status, start)

        model.reset()
        self.assertEqual(model.status, start)
        self.assertEqual(model.actual_iteration, 0)

        # and a second run must not touch the stored configuration either
        model.iteration_bunch(300)
        model.reset()
        self.assertEqual(model.status, start)


if __name__ == "__main__":
    unittest.main()
