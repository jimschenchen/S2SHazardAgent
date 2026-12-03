import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from experiment import CASES, Experiment
from publication import headroom, insufficient


class PublicationTest(unittest.TestCase):
    def test_insufficient_capacity_after_release_is_a_durable_stop(self):
        with TemporaryDirectory() as tmp:
            ex = Experiment(Path(tmp))
            ex.state = {"round": 15, "target_version": 20}
            scores = {c: {"points": 15, "maximum": 24} for c in CASES}
            scores["juiz-de-fora"]["points"] = 21
            ex.finish_round(10, scores)
            state = json.loads(ex.state_file.read_bytes())
            self.assertEqual(state["status"], "headroom_exhausted")
            self.assertEqual(state["insufficient_cases"], ["juiz-de-fora"])
            self.assertEqual(state["headroom"]["juiz-de-fora"], {"available": 3, "required": 5})

    def test_exactly_enough_capacity(self):
        self.assertEqual(insufficient(headroom(19, {"coffee": {"maximum": 47, "points": 46.5}})), [])
