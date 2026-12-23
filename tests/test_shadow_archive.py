import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shadow_archive import Board, Recorder, import_log, read_game
from shadow_review import describe


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.rec = Recorder(self.folder)
        self.board = Board()
        self.board.players["1"] = "2"
        self.board.entities["2"] = {"PLAYSTATE":"WON"}
        self.state = {"我方玩家编号":"1"}

    def test_mulligan_duplicate_cards_and_coin(self):
        from shadow_input import commands
        from shadow_decisions import opening_options
        cards = [dict(name="同名",slot=i,cost=2) for i in range(1,5)]
        self.state.update(起手换牌=cards,我方待选=[],对局={},场面及我方手牌=[])
        options = opening_options(cards)
        self.assertEqual(len(options),16)
        self.assertEqual(len(opening_options(cards[:3])),8)
        routes = commands(self.state,list(options),{})
        for label, slots in options.items():
            self.assertEqual(routes[label], [("click",(512+(i-2.5)*165,310)) for i in slots]+[("click",(512,506))])
        chosen = next(k for k,v in options.items() if v == (3,4))
        self.rec.frame(self.board,1,self.state,list(options),{})
        self.board.openings["id=1"] = [(i,str(i+10),"1") for i in range(1,6)]
        prefix = "GameState.DebugPrintEntitiesChosen() - "
        self.board.feed(prefix+"id=1 Player=self EntitiesCount=2")
        for i in range(2):
            self.board.feed(prefix+f"Entities[{i}]=[entityName=同名 id={11+i} zone=HAND player=1]")
        path = self.rec.path
        self.rec.finish(self.board)
        _,frames,_ = read_game(path)
        self.assertEqual(frames[0]["opening_actual"],chosen)

    def test_late_response(self):
        self.rec.frame(self.board,1,self.state,["A"],{})
        path = self.rec.path
        self.rec.request(1, checks={"生存":{}},hand="h",policy="p")
        self.rec.write("hand_guard",epoch=1,hand="h",detail={"拦截":"曾选错牌"})
        self.state["new"] = True
        self.board.action_log.append(("3","5"))
        self.rec.frame(self.board,2,self.state,[],{})
        self.rec.reply(1,"A",True,True)
        self.rec.finish(self.board)
        self.rec.finish(self.board)
        _,frames,result = read_game(path)
        self.assertEqual(result,"WON")
        self.assertNotIn("new",frames[0]["state"])
        self.assertEqual(frames[0]["versions"],["h","p"])
        self.assertIn("生存",frames[0]["checks"])
        self.assertEqual(frames[0]["guards"][0]["detail"]["拦截"],"曾选错牌")
        self.assertTrue(frames[0]["replies"][0]["stale"])
        self.assertGreaterEqual(frames[0]["replies"][0]["ms"],0)
        self.assertEqual(frames[1]["events"],[["3","5"]])
        self.assertFalse(frames[1]["replies"])

    def test_interrupted_tail(self):
        self.rec.frame(self.board,1,self.state,[],{})
        with self.rec.path.open("ab") as f:
            f.write(b'{"kind":')
        _,frames,result = read_game(self.rec.path)
        self.assertEqual(len(frames),1)
        self.assertIsNone(result)

    def test_write_failure_is_visible(self):
        self.folder.joinpath("blocked").touch()
        self.rec.folder /= "blocked"
        self.rec.frame(self.board,1,self.state,[],{})
        self.assertIn("失败",self.rec.status)

    @patch("shadow_archive.load_cards",return_value={})
    def test_two_games_and_midnight(self,_):
        path = self.folder/"Power.log"
        lines = []
        for result in ["WON","LOST"]:
            for row in ["CREATE_GAME","GameEntity EntityID=1","tag=STATE value=RUNNING",
                        "Player EntityID=2 PlayerID=1","Player EntityID=3 PlayerID=2",
                        "FULL_ENTITY - Creating ID=4 CardID=ABC","tag=ZONE value=HAND","tag=CONTROLLER value=1",
                        "TAG_CHANGE Entity=GameEntity tag=TURN value=1","TAG_CHANGE Entity=GameEntity tag=TURN value=2",
                        f"TAG_CHANGE Entity=2 tag=PLAYSTATE value={result}","TAG_CHANGE Entity=GameEntity tag=STATE value=COMPLETE"]:
                stamp = "00:00:02" if "TURN value=2" in row else "23:59:59"
                lines.append(f"D {stamp}.0 GameState.DebugPrintPower() - {row}\n")
        path.write_text("".join(lines),encoding="utf8")
        games = [read_game(p) for p in import_log(path,self.folder)]
        self.assertEqual([r for _,_,r in games],["WON","LOST"])
        for _,frames,_ in games:
            self.assertEqual([f["stamp"] for f in frames],["23:59:59","00:00:02"])
            self.assertIn("ABC",str(list(describe(frames[0]))))

class StartupTests(unittest.TestCase):
    @unittest.skipUnless(__import__("sys").platform == "win32","Windows listener")
    def test_default_read_only(self):
        self.run_listener(False)

    def run_listener(self,single):
        import shadow_play as app
        import time
        from contextlib import ExitStack
        from unittest.mock import MagicMock
        import logging
        board = Board()
        board.game = "1"
        board.players = {"1":"2","2":"3"}
        board.entities = {"1":{"STATE":"RUNNING","STEP":"MAIN_ACTION","TURN":"1"},
                          "2":{"CURRENT_PLAYER":"1"},"3":{},
                          "4":{"ZONE":"HAND","CONTROLLER":"1","card":"ABC"}}
        board.sequence = "id=1"
        board.end_turn = True
        board.mode, board.format = "GT_RANKED","FT_STANDARD"
        reader = MagicMock(board=board,modified=time.time(),capped=False)
        reader.refresh.return_value = board
        root = app.tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with ExitStack() as stack:
            folder = stack.enter_context(tempfile.TemporaryDirectory())
            rec = Recorder(folder)
            def mock(name,**kw):
                return stack.enter_context(patch.object(app,name,**kw))
            mock("Reader",return_value=reader)
            mock("Recorder",return_value=rec)
            mock("load_cards",return_value={})
            mock("foreground_programs",return_value={"hearthstone.exe"})
            mock("ctypes")
            mock("logging")
            mock("RotatingFileHandler",return_value=logging.NullHandler())
            stack.enter_context(patch.object(app.tk,"Tk",return_value=root))
            stack.enter_context(patch.object(root,"deiconify"))
            schedule = stack.enter_context(patch.object(root,"after"))
            def cycle():
                poll = schedule.call_args.args[1]
                poll()
            stack.enter_context(patch.object(root,"mainloop",side_effect=cycle))
            direct = mock("DirectInput").return_value
            practice = mock("PracticeInput").return_value
            app.main()
            self.assertEqual(len(read_game(rec.path)[1][0]["actions"]),1)
            if not single:
                direct.execute.assert_not_called()
                direct.bind_commands.assert_not_called()
            practice.update.assert_not_called()
