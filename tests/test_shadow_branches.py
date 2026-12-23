import unittest

from shadow_decisions import decisions
from shadow_input import commands
from shadow_state import Board


class BranchTests(unittest.TestCase):
    def setUp(self):
        b = self.b = Board()
        b.game, b.local_side = "1", "1"
        b.players = {"1": "2", "2": "3"}
        b.entities["1"] = dict(TURN="6", STEP="MAIN_ACTION")
        b.entities["2"] = dict(CURRENT_PLAYER="1")
        b.entities["39"] = dict(CONTROLLER="1", ZONE="HAND", ZONE_POSITION="1", card="W")
        for key, side in [("42", "1"), ("44", "2")]:
            b.entities[key] = dict(CONTROLLER=side, ZONE="PLAY", ZONE_POSITION="1", CARDTYPE="MINION")
        self.cards = {"W": dict(name="愤怒", type="SPELL"), "B": dict(name="自然之怒")}
        b.read_option("id=106")
        b.read_option("option 1 type=POWER mainEntity=[entityName=愤怒 id=39 zone=HAND] error=NONE errorParam=")

    def branch(self, n, error="NONE"):
        self.b.read_option(f"subOption {n} entity=[entityName=效果 id=40 zone=SETASIDE cardId=A player=1] error={error} errorParam=")

    def target(self, key, error="NONE"):
        self.b.read_option(f"target 0 entity=[entityName=目标 id={key} zone=PLAY] error={error} errorParam=")

    def routes(self):
        refs = {}
        s, a = decisions(self.b, self.cards, refs)
        return {refs[k]: v for k, v in commands(s, a, refs).items()}

    def test_branch_target_and_hidden_name(self):
        self.branch(0)
        self.target(42)
        self.target(44, "REQ_FRIENDLY_TARGET")
        self.b.entities["41"] = {"card": "B"}
        self.b.read_option("subOption 1 entity=[entityName=UNKNOWN ENTITY [cardType=INVALID] id=41 zone=SETASIDE cardId= player=1] error=NONE errorParam=")
        self.target(44)
        routes = self.routes()
        self.assertEqual(set(routes), {("39", "42", 0), ("39", "44", 1)})
        self.assertEqual(routes["39","44",1][1:], [("click",(632,310)),("click",(512,238))])

    def test_disabled_slot_and_invalid_target(self):
        self.branch(0, "REQ_LITERALLY_UNPLAYABLE")
        self.target(44)
        self.branch(1)
        self.target(44, "REQ_MINION_TARGET")
        self.assertFalse(self.routes())
        self.branch(2)
        self.branch(3, "INVALID")
        self.assertEqual(self.routes()["39",None,2][-1], ("click",(594.5,310)))

    def test_minion_without_catalog_metadata(self):
        self.b.entities["39"].update(card="TREE", CARDTYPE="MINION")
        self.target(42)
        self.target(44)
        routes = self.routes()
        self.assertEqual(routes["39","42"][0][-1], (553,363))
        self.assertEqual(routes["39","42"][-1], ("click",(471,351)))
        self.assertEqual(routes["39","44"][-1], ("click",(512,238)))

    def test_confirm_exact_branch(self):
        self.b.feed("GameState.DebugPrintPower() - BLOCK_START BlockType=PLAY Entity=39 EffectCardId=X Target=44 SubOption=1")
        self.assertEqual(self.b.action_log, [("39","44",1)])

    def test_reordered_used_powers(self):
        self.branch(0)
        self.branch(1, "INVALID")
        self.b.feed("GameState.SendOption() - selectedOption=1 selectedSubOption=0 selectedTarget=0 selectedPosition=0")
        self.b.feed("GameState.DebugPrintPower() - BLOCK_START BlockType=PLAY Entity=39 EffectCardId=X Target=0 SubOption=1")
        self.assertEqual(self.b.action_log, [("39",None,0)])
