import unittest
from types import SimpleNamespace

from shadow_decisions import decisions


class PressureTests(unittest.TestCase):
    def setUp(self):
        self.cards = []
        self.state = {"我方玩家编号":"1", "场面及我方手牌":self.cards,
                      "起手换牌":[], "我方待选":[], "候选动作":{}}
        self.board = SimpleNamespace(snapshot=lambda *_: self.state, options=[], sequence=None)
        self.add("1", "HERO", HEALTH="15")
        self.add("2", "HERO", HEALTH="18", ARMOR="3")

    def add(self, side, kind, **tags):
        card = dict(tags, CONTROLLER=side, type=kind, ZONE="PLAY", 实体=str(len(self.cards)+1))
        self.cards.append(card)
        return card

    def info(self):
        return decisions(self.board, {})[0]["战局评估"]

    def test_next_turn_pressure(self):
        self.add("2", "MINION", WINDFURY="1", ATK="6", EXHAUSTED="1")
        self.add("2", "MINION", DORMANT="1", ATK="3")
        self.add("2", "MINION", CANT_ATTACK="1", ATK="1")
        self.add("2", "WEAPON", WINDFURY="1", HEALTH="2", DAMAGE="1", ATK="1")
        key = "敌方现有随从和武器潜在攻击（未扣嘲讽）"
        self.assertEqual(self.info()["对方场上随从总攻击"], 10)
        self.assertEqual(self.info()[key], 13)
        self.cards[1]["FROZEN"] = "1"
        self.assertEqual(self.info()[key], 12)

    def test_slots_and_remaining_attacks(self):
        self.add("1", "LOCATION")
        self.add("1", "MINION", DORMANT="1")
        attacker = self.add("1", "MINION", WINDFURY="1", ATK="8")
        self.board.options = [dict(source=attacker["实体"], targeted=True, targets=["2"])] * 2
        info = self.info()
        self.assertEqual(info["我方剩余场位"], 4)
        self.assertEqual(info["敌方英雄有效生命"], 21)
        self.assertEqual(info["当前可打脸各攻一次合计"], 8)
        self.assertTrue(info["检查斩杀"])
        attacker["NUM_ATTACKS_THIS_TURN"] = "1"
        self.assertNotIn("检查斩杀", self.info())
        self.assertEqual(self.info()["风怒可能追加伤害"], 0)
