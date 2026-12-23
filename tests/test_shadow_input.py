import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import MagicMock, patch
from shadow_state import Board
from shadow_input import DirectInput, DRAG, CLICK, END_TURN, dispatch


class InputTests(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.board.game = "1"
        self.board.entities["1"] = {"TURN":"6"}
        self.key = (self.board.game_token,0,"id=22","6",None,None)
        self.io = DirectInput()
        self.board.client_turn = "6"
        self.board.client_step = "MAIN_ACTION"
        self.io.reconcile(self.board)
        self.path = MagicMock()
        self.path.stat.return_value.st_size = 123
        self.recipes = {2:("克苏恩的子嗣",[(DRAG,(412,589),(510,363))],("27",None))}
        self.io.frame = (34,self.key,self.path,123,self.recipes,0)
        self.send = self.enterContext(patch("shadow_input.dispatch"))
        self.clock = self.enterContext(patch("shadow_input.time.monotonic",return_value=0))

    def play(self):
        self.io.execute(34,2)
        self.assertIsNone(self.io.sent)

    def test_crowded_hand_drag_origins(self):
        for size, origins in [(9, {4:436, 7:541, 8:588}),
                              (10, {4:423, 5:458, 8:561, 9:596})]:
            cards = [{"实体":str(i), "ZONE_POSITION":str(i), "CONTROLLER":"1",
                      "ZONE":"HAND", "type":"MINION"} for i in range(1,size+1)]
            state = {"起手换牌":[], "我方待选":[], "我方玩家编号":"1",
                     "玩家":{"1":{"CURRENT_PLAYER":"1"}}, "对局":{"STEP":"MAIN_ACTION"},
                     "场面及我方手牌":cards[::-1]}
            refs = {str(i):(str(i),None) for i in range(1,size+1)}
            self.io.bind_commands(34,self.key,self.path,123,state,list(refs),refs,0)
            recipes = self.io.frame[4]
            xs = [recipes[i][1][0][1][0] for i in range(1,size+1)]
            self.assertEqual(xs, sorted(set(xs)))
            for i,x in origins.items():
                self.assertEqual(xs[i-1],x)

    def test_match_and_duplicate(self):
        self.play()
        self.play()
        self.board.action_log.append(("27",None))
        self.io.reconcile(self.board)
        self.assertEqual(self.io.sent,self.key)
        self.io.execute(34,2)
        self.send.assert_called_once()

    def test_wrong_neighbour_survives_game_reset_and_restart(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "guard.json"
        self.io.guard_path = path
        cards = [{"实体":str(i),"ZONE_POSITION":str(i),"CONTROLLER":"1",
                  "ZONE":"HAND","type":"MINION"} for i in range(1,11)]
        state = {"起手换牌":[],"我方待选":[],"我方玩家编号":"1",
                 "玩家":{"1":{"CURRENT_PLAYER":"1"}},"对局":{"STEP":"MAIN_ACTION"},
                 "场面及我方手牌":cards}
        def bind(epoch):
            self.io.bind_commands(epoch,self.key,self.path,123,state,["幼龙","翔龙"],
                                  {"幼龙":("6",None),"翔龙":("7",None)},len(self.board.action_log))
        bind(34)
        self.io.execute(34,1)
        self.assertEqual(self.send.call_args.args[0][0][1],(484,583))
        self.board.action_log.append(("7",None))
        cards[6]["实体"] = "new"
        bind(35)
        self.io.reconcile(self.board)
        self.assertIn("第7张",self.io.notice)
        self.assertEqual(self.io.take_guards()[0][2],{"张数":10,"计划":6,"实际":7})
        self.io.execute(35,1)
        self.send.assert_called_once()
        self.assertIn("手动",self.io.notice)
        self.key = (object(),*self.key[1:])
        bind(36)
        self.io.execute(36,1)
        self.send.assert_called_once()
        self.io.reset()
        bind(37)
        self.io.execute(37,1)
        self.assertIn("手动", self.io.notice)
        self.io = DirectInput(path)
        self.io.reconcile(self.board)
        cards[6]["实体"] = "7"
        bind(38)
        self.io.execute(38,1)
        self.assertIn("拦截", self.io.take_guards()[0][2])
        self.assertIn("手动", self.io.notice)
        self.send.assert_called_once()
        self.io.execute(38,2)
        self.assertEqual(self.send.call_count,2)

    def test_wait_for_client_before_first_attempt(self):
        self.board.client_turn = "5"
        self.io.reconcile(self.board)
        self.play()
        self.clock.return_value = 12
        self.board.client_turn = "6"
        self.board.client_step = "MAIN_START"
        self.io.reconcile(self.board)
        self.send.assert_not_called()
        self.board.client_step = "MAIN_ACTION"
        self.io.reconcile(self.board)
        self.send.assert_called_once()
        self.assertEqual(self.io.pending[7],1)

    def test_deferred_cancelled_on_manual_send(self):
        self.board.client_step = "MAIN_START"
        self.io.reconcile(self.board)
        self.play()
        self.board.options_sent += 1
        self.board.client_step = "MAIN_ACTION"
        self.io.reconcile(self.board)
        self.play()
        self.send.assert_not_called()

    def test_late_action_not_credited(self):
        self.play()
        for t in [3,6]:
            self.clock.return_value = t
            self.io.reconcile(self.board)
        self.clock.return_value = 9
        self.board.action_log.append(("27",None))
        with self.assertLogs("shadow",level="INFO") as logs:
            self.io.reconcile(self.board)
        self.assertIn("source unknown",logs.output[0])
        self.assertIsNone(self.io.sent)

    def test_different_play_from_recording(self):
        self.play()
        self.board.action_log.append(("9",None))
        self.clock.return_value = 6
        self.io.reconcile(self.board)
        self.assertIsNone(self.io.sent)
        self.assertIsNone(self.io.pending)
        self.send.assert_called_once()

    def test_retry_budget(self):
        self.play()
        for t in [1,3,6,9,12,15,18]:
            self.clock.return_value = t
            self.io.reconcile(self.board)
            self.play()
        self.assertEqual(self.send.call_count,6)
        self.clock.return_value = 21
        self.io.reconcile(self.board)
        self.assertEqual(self.send.call_count,7)
        self.board.action_log.append(("27",None))
        self.board.options_sent += 1
        self.io.reconcile(self.board)
        self.assertEqual(self.io.sent,self.key)
        self.clock.return_value = 30
        self.io.reconcile(self.board)
        self.assertEqual(self.send.call_count,7)

    def test_new_frame_cancels(self):
        self.play()
        self.io.frame = (35,*self.io.frame[1:])
        self.clock.return_value = 5
        self.io.reconcile(self.board)
        self.send.assert_called_once()

    def test_attack_retry_after_client_ready(self):
        self.recipes[2] = ("食肉植物 → 哀嚎蒸汽",[(CLICK,(512,351)),(CLICK,(430,238))],("99","54"))
        feed = lambda row: self.board.feed("PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag="+row)
        feed("TURN value=6")
        feed("STEP value=MAIN_START")
        self.play()
        self.clock.return_value = 2.7
        self.io.reconcile(self.board)
        self.send.assert_called_once()
        feed("STEP value=MAIN_ACTION")
        self.clock.return_value = 3.4
        self.io.reconcile(self.board)
        self.clock.return_value = 8
        self.io.reconcile(self.board)
        self.assertEqual(self.send.call_count,3)

    def test_outgoing_option_suppresses_retry(self):
        self.play()
        self.board.feed("GameState.SendOption() - selectedOption=3 selectedTarget=0")
        self.clock.return_value = 4
        self.io.reconcile(self.board)
        self.send.assert_called_once()

    def test_mulligan_waits_for_animation(self):
        self.board.feed("GameState.DebugPrintEntityChoices() - id=1 ChoiceType=MULLIGAN CountMax=3")
        self.key = (*self.key[:4],"id=1",None)
        self.io.frame = (34,self.key,*self.io.frame[2:])
        self.recipes[2] = ("全留",[(CLICK,(512,506))],None)
        self.io.reconcile(self.board)
        self.play()
        self.send.assert_not_called()
        self.clock.return_value = 16
        self.io.reconcile(self.board)
        self.send.assert_called_once()

    def test_mulligan_resume_and_stop_on_send(self):
        self.key = (*self.key[:4],"id=1",None)
        self.board.openings["id=1"] = [(1,"27","1")]
        self.io.frame = (34,self.key,*self.io.frame[2:])
        steps = [(CLICK,(310,310)),(CLICK,(714,310)),(CLICK,(512,506))]
        self.recipes[2] = ("换牌",steps,None)
        def interrupted(route, check, completed):
            completed()
            raise ValueError("等待读取新增日志")
        self.send.side_effect = interrupted
        self.play()
        self.send.side_effect = None
        self.io.reconcile(self.board)
        self.assertEqual(self.send.call_args.args[0],steps[1:])
        self.board.feed("GameState.SendChoices() - id=1 ChoiceType=MULLIGAN")
        self.clock.return_value = 5
        self.io.reconcile(self.board)
        self.assertEqual(self.send.call_count,2)

    def test_mulligan_retries_confirmation_only(self):
        self.board.opening_id = "id=1"
        self.board.openings["id=1"] = [(1,"27","1")]
        self.key = (*self.key[:4],self.board.opening_id,None)
        self.io.frame = (34,self.key,*self.io.frame[2:])
        self.recipes[2] = ("换牌",[(CLICK,(312,310)),(CLICK,(512,506))],None)
        self.play()
        for t in (3,6,9,12,15,21):
            self.clock.return_value = t
            self.io.reconcile(self.board)
            self.assertEqual(self.send.call_args.args[0],[(CLICK,(512,506))])
        self.assertEqual(self.send.call_count,7)

    def test_opponent_mulligan_finishes_first(self):
        self.board.openings = {"id=1":[(1,"20","1")],"id=2":[(1,"27","2")]}
        self.board.feed("GameState.DebugPrintEntitiesChosen() - id=1 Player=other EntitiesCount=0")
        own = self.board.opening_for("2")
        self.assertEqual(own,"id=2")
        self.key = (*self.key[:4],own,None)
        self.io.frame = (34,self.key,*self.io.frame[2:])
        self.recipes[2] = ("换牌",[(CLICK,(512,506))],None)
        self.board.client_step = "BEGIN_MULLIGAN"
        self.io.reconcile(self.board)
        self.play()
        self.send.assert_called_once()
        self.board.feed("GameState.DebugPrintEntitiesChosen() - id=2 Player=self EntitiesCount=1")
        self.io.reconcile(self.board)
        self.assertEqual(self.io.sent,self.key)

    def test_end_turn(self):
        self.recipes[2] = (END_TURN,[(CLICK,(865,300))],None)
        self.play()
        self.board.entities["1"]["TURN"] = "7"
        self.io.reconcile(self.board)
        self.assertEqual(self.io.sent,self.key)

    def test_reset_on_pause(self):
        self.play()
        self.io.reset()
        self.clock.return_value = 6
        self.io.reconcile(self.board)
        self.send.assert_called_once()
        self.assertIsNone(self.io.pending)

    def test_unread_log(self):
        self.path.stat.return_value.st_size += 1
        self.play()
        self.send.assert_not_called()
        self.path.stat.return_value.st_size = 123
        self.io.reconcile(self.board)
        self.send.assert_called_once()

    def test_dispatch_failure(self):
        self.send.side_effect = [OSError("failure"),None]
        self.play()
        self.assertEqual(self.io.notice,"failure")
        self.clock.return_value = 3
        self.io.reconcile(self.board)
        self.assertEqual(self.send.call_count,2)


class MouseTests(unittest.TestCase):
    @patch("shadow_input.time.sleep")
    @patch("shadow_input.u")
    @patch("shadow_input.VirtualMouse")
    def test_scaled_route(self,mouse,u,sleep):
        u.GetForegroundWindow.return_value = 7
        u.GetWindowTextW.side_effect = lambda h,b,n:setattr(b,"value","炉石传说")
        u.GetClassNameW.side_effect = lambda h,b,n:setattr(b,"value","UnityWndClass")
        u.GetAncestor.return_value = 7
        u.GetAsyncKeyState.return_value = 0
        m = mouse.return_value
        m.hwnd = 7
        m.bounds.return_value = (10,20,1920,1080)
        def cursor(p):
            p._obj.x,p._obj.y = 970,560
            return True
        u.GetCursorPos.side_effect = cursor
        dispatch([(DRAG,(512,320),(512,480))],lambda:None)
        m.action.assert_called_once_with((960,540),(960,810))
        u.GetAncestor.return_value = 99
        with self.assertRaises(ValueError):
            dispatch([(DRAG,(512,320),(512,480))],lambda:None)
        m.action.assert_called_once()
