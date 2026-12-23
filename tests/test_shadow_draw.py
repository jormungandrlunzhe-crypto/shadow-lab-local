import unittest
from shadow_draw import project, draw_checks
from shadow_state import Board
from shadow_plan import decision_checks


class DrawTests(unittest.TestCase):
    def test_cross_empty(self):
        r = project(9,10,2,3,24,[("draw",4)])
        self.assertEqual((r["手牌"],r["牌库"],r["爆牌"],r["疲劳逐次"]),(10,0,1,[4,5]))
        self.assertEqual(r["剩余血甲"],15)

    def test_full_empty_and_generation(self):
        r = project(12,12,0,0,10,[("play",1),("generate",2),("draw",1)])
        self.assertEqual((r["生成溢出"],r["爆牌"],r["疲劳伤害"]),(1,0,1))

    def test_root_and_agent_logs(self):
        s = {"玩家":{"1":{"FATIGUE":"9"},"2":{}},"我方玩家编号":"1","我方牌库":{"张数":0},
             "对方牌库张数":7,"对方手牌数":10,
             "场面及我方手牌":[{"CONTROLLER":"1","ZONE":"HAND","card":"MEND_043"},
                           {"CONTROLLER":"2","ZONE":"PLAY","card":"CAP_004"}],
             "战局评估":{"我方英雄有效生命":20,"敌方现有随从和武器潜在攻击（未扣嘲讽）":12}}
        s["抽牌推演"] = d = draw_checks(s)
        self.assertEqual(d["我方"]["风险情景"]["根心一次"],[0,0,10,13,0,21,2])
        self.assertEqual(d["对方"]["若直接自然抽一张"]["爆牌"],1)
        self.assertEqual(decision_checks(s,{})["撑到下次自然抽牌后"]["未扣阻挡时至少需抵消"],3)
        s["玩家"]["1"]["FATIGUE"]="3"
        s["战局评估"]["我方英雄有效生命"]=24
        self.assertEqual(draw_checks(s)["我方"]["风险情景"]["若对方特工亡语两次"],[0,0,22,2,0,30,-6])

    def test_order(self):
        self.assertEqual(project(3,10,0,3,4,[("draw",1),("armor",3)])["剩余血甲"],0)
        self.assertEqual(project(3,10,0,3,4,[("armor",3),("draw",1)])["剩余血甲"],3)

    def test_player_tags(self):
        b = Board()
        for line in ["GameEntity EntityID=1","Player EntityID=2 PlayerID=1",
                     "tag=MAXHANDSIZE value=12","Player EntityID=3 PlayerID=2",
                     "TAG_CHANGE Entity=2 tag=FATIGUE value=3",
                     "FULL_ENTITY - Creating ID=4 CardID=","tag=CONTROLLER value=2","tag=ZONE value=DECK"]:
            b.feed("GameState.DebugPrintPower() - "+line)
        s = b.snapshot("1",{})
        self.assertEqual(s["对方牌库张数"],1)
        self.assertEqual(draw_checks(s)["我方"]["上限"],12)
        self.assertEqual(draw_checks(s)["我方"]["若直接自然抽一张"]["疲劳伤害"],4)
