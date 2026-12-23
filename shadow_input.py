"""Convert logged standard-board slots to client coordinates, then submit Win32 input."""
import ctypes
import hashlib
import json
import logging
from collections import deque
import threading
import time
from ctypes import wintypes

from shadow_decisions import opening_options
from practice_input import Input, Mouse, Payload, send
from virtual_mouse import VirtualMouse, u
from shadow_timeline import LABELS, timeline_point

CLICK = "click"
DRAG = "drag"
END_TURN = "结束回合，保留手中资源"


def confirmation_deadline(attempt):
    # Initial submission plus five fast retries, then slow down.
    return time.monotonic() + (2.5 if attempt <= 5 else 6.0)

# Drag origins in the visible portion of each card, left to right, on the
# 1024 x 640 board. The six-card row uses the saved fullscreen board capture.
# Other rows approximate the fan and can be calibrated independently.
HAND_POINTS = {
    1: ((489, 586),),
    2: ((448, 588), (530, 588)),
    3: ((407, 592), (489, 584), (571, 592)),
    4: ((374, 598), (451, 585), (527, 585), (604, 598)),
    5: ((358, 602), (422, 588), (486, 582), (551, 588), (616, 602)),
    6: ((349, 604), (401, 591), (455, 582), (511, 582), (564, 591), (619, 604)),
    7: ((340, 607), (388, 595), (436, 586), (484, 582), (532, 586), (580, 595), (628, 607)),
    8: ((337, 609), (379, 598), (421, 589), (463, 583), (505, 583), (547, 589), (589, 598), (631, 609)),
    # Dec 16 replays: right-neighbour hits. Shift 9/7 half a slot (3 of 3),
    # other affected slots about a quarter. Keep previously tuned 10/6 and 10/7.
    9: ((332, 611), (370, 600), (408, 592), (436, 585), (484, 582), (522, 585), (541, 592), (588, 600), (636, 611)),
    10: ((329, 612), (363, 602), (398, 594), (423, 587), (458, 583), (484, 583), (518, 587), (561, 594), (596, 602), (639, 612)),
}


def commands(state, actions, refs):
    side = state["我方玩家编号"]
    opening = state["起手换牌"]
    choices = state["我方待选"]
    result = {}
    if opening or choices:
        group = opening or choices
        count = len(group)
        if choices and not opening and any(c.get("card") in LABELS for c in choices):
            slots = {c["slot"]: c.get("card") for c in choices}
            if count != 2 or set(slots.values()) != set(LABELS):
                return {}
            return {label: [("timeline", slots[int(label.split("项", 1)[0][1:])])]
                    for label in actions}
        if count not in ((3, 4) if opening else (2, 3, 4)) or sorted(c["slot"] for c in group) != list(range(1, count + 1)):
            return {}
        spacing = (202 if opening else 240) if count <= 3 else 165
        points = {c["slot"]: (512 + (c["slot"] - (count+1)/2)*spacing, 310) for c in group}
        options = opening_options(opening) if opening else {}
        for label in actions:
            if opening:
                if label in options:
                    result[label] = [(CLICK, points[slot]) for slot in options[label]] + [(CLICK, (512, 506))]
            else:
                slot = int(label.split("项", 1)[0][1:])
                result[label] = [(CLICK, points[slot])]
        return result
    if "凝视目标" not in state and (state["玩家"][side].get("CURRENT_PLAYER") != "1" or state["对局"].get("STEP") != "MAIN_ACTION"):
        return {}
    entities = {e["实体"]: e for e in state["场面及我方手牌"]}
    points = {}
    for own in (True, False):
        cards = [e for e in entities.values() if (e.get("CONTROLLER") == side) == own]
        for area in ("HAND", "PLAY"):
            row = [e for e in cards if e.get("ZONE") == area and
                   (area == "HAND" or e.get("type") in ("MINION", "LOCATION") or e.get("CARDTYPE") in ("MINION", "LOCATION"))]
            n = len(row)
            positions = [int(e.get("ZONE_POSITION") or 0) for e in row]
            if sorted(positions) != list(range(1,n+1)):
                continue
            for e, pos in zip(row, positions):
                if area == "HAND":
                    if n in HAND_POINTS:
                        points[e["实体"]] = HAND_POINTS[n][pos - 1]
                    else:
                        # Preserve the existing fallback for expanded hands.
                        points[e["实体"]] = (489 + (pos-(n+1)/2)*320/n, 598)
                else:
                    points[e["实体"]] = (512 + (pos-(n+1)/2)*82, 351 if own else 238)
        for e in cards:
            kind = e.get("CARDTYPE") or e.get("type")
            if e.get("ZONE") == "PLAY" and kind in ("HERO", "HERO_POWER"):
                points[e["实体"]] = (512 if kind == "HERO" else 618, 485 if own else 118)
    for label in actions:
        if label == END_TURN:
            result[label] = [(CLICK, (865, 300))]
        elif label in refs:
            src, dst, *branch = refs[label]
            if src == "gaze":
                if dst in state.get("凝视目标", []) and dst in points:
                    result[label] = [(CLICK, points[dst])]
                continue
            if src not in points or (dst is not None and dst not in points):
                continue
            card = entities[src]
            hand = card.get("ZONE") == "HAND"
            minion = hand and (card.get("CARDTYPE") or card.get("type")) == "MINION"
            placement = (510, 363)
            target = points.get(dst)
            if minion and dst is not None:
                # Place at the right edge so existing friendly slots move left by half a slot.
                allies = [e for e in entities.values() if e.get("CONTROLLER") == side
                          and e.get("ZONE") == "PLAY"
                          and (e.get("CARDTYPE") or e.get("type")) in ("MINION", "LOCATION")]
                if len(allies) >= 7 or any(e["实体"] not in points for e in allies):
                    continue
                placement = (512 + len(allies)*41, 363)
                if entities[dst] in allies:
                    target = (target[0]-41, target[1])
            if branch:
                count = state.get("分支选项", {}).get(src)
                if count not in (2, 3, 4) or not 0 <= branch[0] < count:
                    continue
                x = 512 + (branch[0] - (count-1)/2)*(165 if count == 4 else 240)
                steps = [(DRAG, points[src], placement) if hand else (CLICK, points[src])]
                steps.append((CLICK, (x, 310)))
                if target:
                    steps.append((CLICK, target))
                result[label] = steps
            elif hand:
                result[label] = [(DRAG, points[src], placement if minion else target or placement)]
                if minion and target:
                    result[label].append((CLICK, target))
            else:
                result[label] = [(CLICK, points[src])]
                if dst is not None:
                    result[label].append((CLICK, points[dst]))
    return result


def dispatch(steps, check, completed=None):
    """Validate the entire route before pressing, then move over multiple frames."""
    hwnd = u.GetForegroundWindow()
    title, cls = ctypes.create_unicode_buffer(128), ctypes.create_unicode_buffer(64)
    u.GetWindowTextW(wintypes.HWND(hwnd), title, len(title))
    u.GetClassNameW(wintypes.HWND(hwnd), cls, len(cls))
    if title.value not in {"炉石传说", "爐石戰記", "Hearthstone"} or cls.value != "UnityWndClass":
        raise ValueError("游戏不在前台")
    mouse = VirtualMouse(title.value)
    if mouse.hwnd != hwnd:
        raise ValueError("游戏窗口已切换")
    bounds = mouse.bounds()
    left, top, width, height = bounds
    scale = min(width/1024, height/640)

    def convert(point):
        x = round(width/2 + (point[0]-512)*scale)
        y = round(height/2 + (point[1]-320)*scale)
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("坐标超出客户区")
        if u.GetAncestor(u.WindowFromPoint(wintypes.POINT(left+x,top+y)),2) != hwnd:
            raise ValueError("目标位置被遮挡")
        return x,y

    if steps[0][0] == "timeline":
        x,y = timeline_point(bounds, steps[0][1])
        if u.GetForegroundWindow() != hwnd or mouse.bounds() != bounds:
            raise ValueError("游戏窗口已切换")
        check()
        route = [[convert((512+(x-width/2)/scale,320+(y-height/2)/scale))]]
    else:
        route = [[convert(p) for p in step[1:]] for step in steps]
    logging.getLogger("shadow").info("input route client=%sx%s points=%s",width,height,route)
    for i,points in enumerate(route):
        if i:
            time.sleep(.35 if steps[0][0] == DRAG or len(route) == 3 else .16)
        if mouse.bounds() != bounds:
            raise ValueError("窗口位置或大小已变化")
        mouse.move(*points[0])
        time.sleep(.065)
        if u.GetForegroundWindow() != hwnd:
            raise ValueError("游戏窗口已切换")
        check()
        if mouse.bounds() != bounds:
            raise ValueError("窗口位置或大小已变化")
        pos = wintypes.POINT()
        if not u.GetCursorPos(ctypes.byref(pos)) or (pos.x-left,pos.y-top) != points[0]:
            raise ValueError("鼠标未停在预定位置")
        if u.GetAsyncKeyState(1) & 0x8000:
            raise ValueError("鼠标左键已按下")
        if len(points)==2:
            mouse.action(*points)
        else:
            down,up = [Input(0,Payload(mouse=Mouse(flags=f))) for f in (2,4)]
            send(hwnd,[down])
            try:
                time.sleep(.055)
            finally:
                if u.SendInput(1,ctypes.byref(up),ctypes.sizeof(Input)) != 1:
                    raise OSError("鼠标释放失败")
        if completed:
            completed()


HAND_VERSION = hashlib.sha256(repr(HAND_POINTS).encode()).hexdigest()[:10]


def slot_key(size, pos):
    row = HAND_POINTS.get(size)
    return (size, pos, *row[pos-1]) if row and pos and 1 <= pos <= size else (size, pos)


class DirectInput:
    def __init__(self, guard_path=None):
        self.lock = threading.RLock()
        self.guard_path = guard_path
        self.blocked_slots = set()
        self.guard_error = False
        self.guard_version = None
        if guard_path is not None:
            try:
                saved = json.loads(guard_path.read_text(encoding="utf8"))
                if not isinstance(saved, list) or any(
                    not isinstance(k, list) or len(k) not in (2,4) or
                    any(type(v) is not int for v in k) for k in saved):
                    raise ValueError("invalid hand guard")
                self.blocked_slots.update(map(tuple, saved))
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                self.guard_error = True
                logging.getLogger("shadow").exception("hand guard unreadable")
        self.submissions = deque()
        self.guards = deque()
        self.last_skip = None
        self.reset()

    def reset(self):
        with self.lock:
            self.frame = self.pending = self.deferred = self.sent = None
            self.options_sent = 0
            self.opening_progress = None
            self.manual_opening = None
            self.opening_sent = set()
            self.opening_ready_at = 0
            self.client_ready = False
            self.obsolete = None
            self.unverified = False
            self.notice = ""
            self.hand_slots = {}
            self.submitted_hand = {}

    def bind_commands(self, version, key, path, offset, state, actions, refs, cursor):
        recipes = commands(state, actions, refs)
        with self.lock:
            if self.notice.startswith("手牌保护") and self.guard_version != version:
                self.notice = ""
            self.guard_version = version
            self.hand_slots = {
                e["实体"]: int(e["ZONE_POSITION"]) for e in state.get("场面及我方手牌", [])
                if e.get("ZONE") == "HAND" and e.get("CONTROLLER") == state["我方玩家编号"]
                and str(e.get("ZONE_POSITION")).isdigit()
            }
            self.frame = (version, key, path, offset, {
                index: (label, recipes[label], refs.get(label))
                for index, label in enumerate(actions, 1) if label in recipes
            },cursor)

    def skipped(self, version, label, reason):
        detail = (version, label, reason)
        if detail != self.last_skip:
            logging.getLogger("shadow").info("input skipped epoch=%s action=%s reason=%s", *detail)
            self.last_skip = detail

    def take_submissions(self):
        with self.lock:
            batch = list(self.submissions)
            self.submissions.clear()
            return batch

    def take_guards(self):
        with self.lock:
            batch = list(self.guards)
            self.guards.clear()
            return batch

    def reconcile(self, board):
        with self.lock:
            self.options_sent = board.options_sent
            self.opening_sent = board.opening_sent
            # Choices are logged before the opening animation has finished.
            self.opening_ready_at = board.opening_started + 16 if board.opening_started is not None else 0
            current = board.entities.get(board.game,{})
            self.client_ready = (board.client_turn is not None
                                 and board.client_turn == current.get("TURN")
                                 and board.client_step == "MAIN_ACTION")
            if self.pending:
                version,key,command,label,pair,cursor,deadline,attempt,submitted = self.pending
                game,_,_,turn,opening,pick = key
                events = board.action_log[cursor:]
                same = board.game_token is game
                if label == END_TURN:
                    matched = current.get("TURN") not in (None,turn)
                elif pair and pair[0] == "gaze":
                    matched = board.gaze_confirmed == (pick, pair[1])
                    if same and not matched and board.gaze and board.gaze["id"] == pick and board.gaze["sent"]:
                        self.notice = "凝视目标已发送，等待确认"
                        return
                elif pair is not None:
                    matched = pair in events
                elif opening:
                    matched = opening not in board.openings
                else:
                    matched = pick is not None and pick != board.choice_id
                unchanged = (self.frame and self.frame[:2] == (version,key)
                             and command in self.frame[4] and self.frame[4][command][0] == label
                             and self.frame[4][command][2] == pair)
                if same and matched and pick and any(name+"时间线" in label for name in LABELS.values()) and (
                        board.last_choice_id != pick or not board.last_choice
                        or board.last_choice["name"] != label.partition(" · ")[2]):
                    self.notice = "时间线选择与计划不符，重新判断"
                    self.skipped(version,label,self.notice)
                elif same and matched:
                    self.notice = ""
                    if self.unverified or (time.monotonic() > deadline and board.options_sent == submitted):
                        self.obsolete = (version,key)
                        logging.getLogger("shadow").info("late match; source unknown epoch=%s action=%s",version,label)
                    else:
                        self.sent = key
                        logging.getLogger("shadow").info("game log confirmed epoch=%s action=%s",version,label)
                elif (same and pair and events and not self.unverified
                      and pair[0] in self.submitted_hand and events[0][0] in self.submitted_hand
                      and pair[0] != events[0][0]):
                    expected = self.submitted_hand[pair[0]]
                    actual = self.submitted_hand[events[0][0]]
                    size = len(self.submitted_hand)
                    self.blocked_slots.add(slot_key(size, expected))
                    self.guards.append((game,version,{"张数":size,"计划":expected,"实际":actual}))
                    self.notice = f"手牌保护：{size}张选第{expected}张却打出第{actual}张，原坐标已停用"
                    if self.guard_path is not None and not self.guard_error:
                        try:
                            self.guard_path.parent.mkdir(parents=True, exist_ok=True)
                            tmp = self.guard_path.with_suffix(".tmp")
                            tmp.write_text(json.dumps(sorted(self.blocked_slots)), encoding="utf8")
                            tmp.replace(self.guard_path)
                        except OSError:
                            logging.getLogger("shadow").exception("hand guard save failed")
                            self.notice += "，仅本次运行有效"
                    self.skipped(version,label,self.notice)
                elif not same or events or not unchanged:
                    self.notice = ""
                    self.skipped(version,label,"局面已变化，未确认原动作")
                elif time.monotonic() < deadline:
                    return
                elif board.options_sent != submitted:
                    self.notice = "游戏已发送操作，等待结算"
                    return
                else:
                    if not opening and not pick and not self.client_ready:
                        self.notice = "等待客户端进入操作阶段再重试"
                        return
                    self.pending = None
                    self.skipped(version,label,f"未确认，原局面第{attempt}次重试")
                    self.execute(version,command,attempt=attempt+1)
                    return
                self.pending = None
            if self.deferred:
                version,key,command,attempt,submitted = self.deferred
                self.deferred = None
                if self.frame and self.frame[:2] == (version,key) and submitted == self.options_sent:
                    self.execute(version,command,attempt=attempt)
                else:
                    if submitted != self.options_sent:
                        self.obsolete = (version,key)
                    self.notice = ""

    def execute(self, version, command_id, *, attempt=1):
        with self.lock:
            if not self.frame:
                return
            epoch,key,path,offset,recipes,cursor = self.frame
            if epoch != version or type(command_id) is not int or command_id not in recipes:
                self.skipped(version,command_id,"决策已过期" if epoch != version else "无可执行命令")
                return
            if (version,key) == self.obsolete or key == self.sent or self.pending or (self.deferred and self.deferred[:2] == (version,key)):
                return
            label,steps,pair = recipes[command_id]
            if pair and pair[0] in self.hand_slots and (self.guard_error or
                    slot_key(len(self.hand_slots),self.hand_slots[pair[0]]) in self.blocked_slots):
                reason = "记录损坏" if self.guard_error else "该坐标曾选错牌"
                self.notice = f"手牌保护：{reason}，请手动打出第{self.hand_slots[pair[0]]}张"
                if self.last_skip != (version,label,self.notice):
                    self.guards.append((key[0],version,{"张数":len(self.hand_slots),
                                        "计划":self.hand_slots[pair[0]],"拦截":reason}))
                self.skipped(version,label,self.notice)
                return
            if not key[4] and not key[5] and not self.client_ready:
                self.notice = "等待客户端进入操作阶段"
                self.deferred = (version,key,command_id,attempt,self.options_sent)
                self.skipped(version,label,self.notice)
                return
            self.unverified = False
            if key[4]:
                if key[4] in self.opening_sent:
                    self.notice = "换牌已发送，等待结算"
                    return
                if time.monotonic() < self.opening_ready_at:
                    self.notice = "已选好起手牌，等待开场动画"
                    self.deferred = (version,key,command_id,attempt,self.options_sent)
                    return
                identity = (key[0], key[4])
                if self.manual_opening == identity:
                    self.notice = "换牌受干扰，请手动核对并确认"
                    return
                if not self.opening_progress or self.opening_progress[0] != identity:
                    self.opening_progress = [identity, label, 0]
                progress = self.opening_progress
                if progress[1] != label:
                    if progress[2]:
                        self.notice = "换牌方案已变化，请手动确认"
                        return
                    progress[1] = label
                steps = steps[min(progress[2], len(steps)-1):]
                def completed():
                    progress[2] += 1
            def check():
                if path.stat().st_size != offset:
                    raise ValueError("等待读取新增日志")
            self.deferred = None
            try:
                check()
                if key[4]:
                    dispatch(steps,check,completed)
                    progress[2] = len(recipes[command_id][1])
                else:
                    dispatch(steps,check)
            except (ValueError,OSError) as exc:
                self.skipped(version,label,str(exc))
                self.notice = str(exc)
                if key[4] and (isinstance(exc, OSError) or str(exc) in ("鼠标左键已按下","鼠标未停在预定位置")):
                    self.manual_opening = identity
                    self.obsolete = (version,key)
                    self.notice = "换牌受干扰，请手动核对并确认"
                    return
                if str(exc) in ("游戏不在前台","等待读取新增日志","目标位置被遮挡"):
                    self.deferred = (version,key,command_id,attempt,self.options_sent)
                else:
                    self.unverified = True
                    self.pending = (version,key,command_id,label,pair,cursor,confirmation_deadline(attempt),attempt,self.options_sent)
                return
            self.submitted_hand = self.hand_slots
            self.submissions.append((key[0],version,label,attempt))
            self.pending = (version,key,command_id,label,pair,cursor,confirmation_deadline(attempt),attempt,self.options_sent)
            self.notice = "等待游戏确认"
            logging.getLogger("shadow").info("input submitted epoch=%s attempt=%s action=%s expected=%s",
                                             version,attempt,label,pair)
