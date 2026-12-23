import unittest
from unittest.mock import Mock, patch
from shadow_state import Board
from shadow_decisions import decisions
from shadow_input import DirectInput, commands


class GazeTests(unittest.TestCase):
    def setUp(self):
        b = self.b = Board()
        b.game, b.local_side = "1", "2"
        b.players = {"1":"2", "2":"3"}
        b.entities["1"] = {"TURN":"8", "STEP":"MAIN_ACTION"}
        for i in range(1,4):
            b.entities[str(100+i)] = dict(ZONE="PLAY", CARDTYPE="MINION",
                CONTROLLER="1", ZONE_POSITION=str(i), card="X")
        self.cards = {"X":{"name":"敌方随从","type":"MINION"}}

    def feed(self, text, chosen=False):
        kind = "EntitiesChosen" if chosen else "EntityChoices"
        self.b.feed(f"GameState.DebugPrint{kind}() - {text}")

    def start(self, card="BE_013t3", owner="2"):
        self.feed("id=4 Player=Me ChoiceType=GENERAL")
        self.feed("id=4 Player=Me EntitiesCount=1", True)
        self.feed(f"Entities[0]=[entityName=克苏恩的凝视 id=116 zone=SETASIDE cardId={card} player=2]", True)
        self.feed("id=5 Player=Me ChoiceType=TARGET CountMin=1 CountMax=1")
        self.feed(f"Source=[entityName=奥术封印 id=42 zone=PLAY cardId=BE_EVENT_106 player={owner}]")
        self.feed("Entities[0]=[entityName=敌方随从 id=103 zone=PLAY cardId=X player=1]")

    def actions(self):
        refs = {}
        state, actions = decisions(self.b,self.cards,refs)
        return state,actions,refs

    def test_multiple(self):
        self.start("BE_013t6")
        self.feed("Entities[1]=[entityName=敌方随从 id=101 zone=PLAY cardId=X player=1]")
        s,a,r = self.actions()
        self.assertEqual(len(a),2)
        self.assertEqual(commands(s,a,r)[a[0]],[("click",(594,238))])
        self.assertEqual(commands(s,a,r)[a[1]],[("click",(430,238))])

    def test_wrong_owner(self):
        self.start(owner="1")
        self.assertFalse(self.actions()[1])

    def test_other_skill(self):
        self.start("OTHER")
        self.assertIsNone(self.b.gaze)

    @patch("shadow_input.dispatch")
    def test_send_and_confirm(self, dispatch):
        self.start()
        s,a,r = self.actions()
        self.assertEqual(len(a),1)
        io = DirectInput()
        key = (self.b.game_token,2,None,"8",None,"id=5")
        path = Mock()
        path.stat.return_value.st_size = 55
        io.bind_commands(1,key,path,55,s,a,r,0)
        io.execute(1,1)
        dispatch.assert_called_once()
        self.b.feed("GameState.SendChoices() - id=5 ChoiceType=TARGET")
        self.assertFalse(self.actions()[1])
        io.frame = None
        io.reconcile(self.b)
        self.assertIsNotNone(io.pending)
        self.feed("id=5 Player=Me EntitiesCount=1",True)
        self.feed("Entities[0]=[entityName=敌方随从 id=103 zone=PLAY cardId=X player=1]",True)
        io.reconcile(self.b)
        self.assertEqual(io.sent,key)
        self.assertIsNone(io.pending)
        self.assertEqual(self.b.last_choice["card"],"BE_013t3")
