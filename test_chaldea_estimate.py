"""Offline scenarios use real Atlas CN skills and Laplace's zero-based indexes."""

import unittest
from chaldea_estimate import estimate


def _member(sid, ids):
    return dict(svtId=sid, skillIds=ids, skillLvs=[10, 10, 10])


def _doc():
    return {
        "team": {
            "onFieldSvts": [
                _member(200200, [2167650, 97550, 302650]),
                _member(504500, [761450, 762550, 763650]),
                _member(604200, [905550, 906550, 907550]),
            ]
        },
        "actions": [
            dict(type="skill", svt=0, skill=2),
            dict(type="skill", svt=1, skill=0),
            dict(type="skill", svt=1, skill=1, options=dict(playerTarget=0)),
            dict(
                type="attack", attacks=[dict(svt=1, isTD=True), dict(svt=0, isTD=True)]
            ),
        ],
    }


class Estimates(unittest.TestCase):
    def test_initial_unknown_and_level(self):
        doc = _doc()
        doc["team"]["onFieldSvts"][1]["skillLvs"][1] = 1
        # The second turn must not be credited to the first.
        doc["actions"].append(
            dict(type="skill", svt=2, skill=0, options=dict(playerTarget=0))
        )
        r = estimate(doc)
        self.assertEqual(r["np_order"], [2, 1])
        self.assertEqual(r["direct_gain"], [70, 30, 30])
        self.assertEqual(r["required_initial"], [30, 70, None])
        self.assertIsNone(r["initial_np"])
        self.assertIsNone(r["shortfall"])
        self.assertEqual(estimate(doc, [10, 80, 0])["shortfall"], [20, 0, None])

    def test_exact_upgrade_and_ignored_master(self):
        doc = _doc()
        doc["team"]["onFieldSvts"][0]["skillIds"][2] = 6650
        doc["actions"].insert(0, dict(type="skill", skill=0))
        r = estimate(doc)
        self.assertEqual(r["required_initial"], [50, 70, None])
        self.assertIn("御主", r["warnings"][0])
        doc["team"]["onFieldSvts"][0]["skillIds"][2] = 97550
        self.assertFalse(estimate(doc)["available"])

    def test_forms_and_locked_skill(self):
        doc = _doc()
        front = doc["team"]["onFieldSvts"]
        front[0] = _member(304800, [886450, 887450, 888550])
        self.assertFalse(estimate(doc)["available"])
        self.assertFalse(estimate(doc, melusine_form=3)["available"])
        self.assertEqual(estimate(doc, melusine_form=2)["required_initial"][0], 0)
        front[0]["skillIds"][2] = 888575
        self.assertEqual(estimate(doc, melusine_form=3)["required_initial"][0], 50)
        front[0] = _member(505300, [2238550, 2239550, 2240550])
        self.assertIn("锁定", estimate(doc)["reason"])

    def test_swap_repeat_and_target(self):
        doc = _doc()
        doc["team"]["mysticCode"] = {"mysticCodeId": 210}
        doc["actions"].insert(0, dict(type="skill", skill=2))
        self.assertIn("换人", estimate(doc)["reason"])
        doc["actions"][0] = doc["actions"][1]
        self.assertIn("重复", estimate(doc)["reason"])
        doc["actions"].pop(0)
        doc["actions"][2]["options"] = {}
        self.assertFalse(estimate(doc)["available"])

    def test_uncertain_or_malformed_inputs(self):
        for values in (False, [], [1, 2], [True, 0, 0], [0, 0, -1], [0, 0, 301]):
            self.assertFalse(estimate(_doc(), values)["available"])
        doc = _doc()
        doc["actions"][-1]["attacks"][0]["anyServant"] = True
        for d in (None, {}, doc):
            self.assertFalse(estimate(d)["available"])
