import json
import os
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT = Path(os.environ.get("HEARTHSTONE_LOGS", Path(os.environ.get("ProgramFiles(x86)", "Programs")) / "Hearthstone" / "Logs"))
FIELDS = set("""ZONE CONTROLLER CARDTYPE ZONE_POSITION COST ATK HEALTH DAMAGE ARMOR EXHAUSTED
TAUNT DIVINE_SHIELD STEALTH FROZEN WINDFURY RUSH CHARGE POISONOUS LIFESTEAL
IMMUNE CANT_ATTACK NUM_ATTACKS_THIS_TURN DURABILITY SILENCED DORMANT
RESOURCES RESOURCES_USED TEMP_RESOURCES OVERLOAD_LOCKED TURN CURRENT_PLAYER
PLAYSTATE STEP PLAYER_ID STATE MAXHANDSIZE FATIGUE""".split())


def log_instant(line):
    """Map a local Power.log timestamp to monotonic time, including late reads."""
    match = re.match(r"^\w (\d\d):(\d\d):(\d\d\.\d+)", line)
    if not match:
        return None
    now = time.time()
    local = time.localtime(now)
    clock = local.tm_hour*3600 + local.tm_min*60 + local.tm_sec + now%1
    stamp = int(match[1])*3600 + int(match[2])*60 + float(match[3])
    age = (clock-stamp+43200)%86400-43200
    return time.monotonic() - max(0, age)


def load_cards():
    cards = {c["id"]: c for c in json.loads((ROOT / "cards.latest.zhCN.json").read_text(encoding="utf-8"))}
    cards.update(json.loads((ROOT / "hearth_extra.zhCN.json").read_text(encoding="utf-8")))
    return cards


class Board:
    def __init__(self):
        self.entities = {}
        self.players = {}
        self.aliases = {}
        self.current = None
        self.game = None
        self.local_side = None
        self.names = {}
        self.options = []
        self.option = None
        self.parent_option = None
        self.sent_branch = None
        self.sequence = None
        self.end_turn = False
        self.plays = []
        self.mode = ""
        self.format = ""
        self.attacks = []
        self.choice_id = None
        self.choices = []
        self.last_choice = None
        self.last_choice_id = None
        self.gaze_next = self.gaze = self.gaze_confirmed = None
        self.openings = {}
        self.opening_sent = set()
        self.opening_sizes = {}
        self.opening_started = None
        self.turn_seconds = None
        self.clock_turn = self.clock_start = self.mulligan_start = None
        self.opening_results = {}
        self.reading_opening = None
        self.opening_id = None
        self.strategy = ""
        self.action_log = []
        self.client_turn = self.client_step = None
        self.options_sent = 0
        self.choice_count = 0
        self.game_token = object()
        self.reading_pick = False

    def decision_end(self, opening=False):
        turn = self.entities.get(self.game, {}).get("TURN")
        start = self.mulligan_start if opening else self.clock_start if turn == self.clock_turn else None
        if start is not None and self.turn_seconds:
            return start + self.turn_seconds
        return None

    def opening_for(self, side):
        return next((ident for ident, group in self.openings.items()
                     if any(owner == side for _, _, owner in group)), None)

    def record_opening(self):
        group, count, kept = self.reading_opening
        if len(kept) == count and kept <= {key for _, key, _ in group}:
            for slot, key, side in group:
                self.opening_results.setdefault(side, {})[slot] = key in kept
            self.reading_opening = None

    def resolve(self, ref):
        if ref == "GameEntity":
            return self.game
        ref = ref.removeprefix("Entity=")
        match = re.search(r"\bid=(\d+)", ref)
        if match:
            return match[1]
        return ref if ref.isdecimal() else self.aliases.get(ref)

    def feed(self, line):
        sent_opening = re.search(r"GameState\.SendChoices\(\) - (id=\d+) ChoiceType=MULLIGAN", line) if "SendChoices" in line else None
        if sent_opening:
            self.opening_sent.add(sent_opening[1])
            return
        if self.gaze and "GameState.SendChoices() - " + self.gaze["id"] + " ChoiceType=TARGET" in line:
            self.gaze["sent"] = True
            self.options_sent += 1
            return
        if "GameState.SendOption()" in line:
            self.options_sent += 1
            self.sent_branch = None
            sent = re.search(r"selectedOption=(\d+) selectedSubOption=(\d+) selectedTarget=(\d+)", line)
            if sent:
                for option in self.options:
                    if option.get("index") == sent[1] and option.get("branch") == int(sent[2]):
                        self.sent_branch = (option["source"], None if sent[3] == "0" else sent[3], int(sent[2]))
                        break
            return
        if "PowerTaskList.DebugPrintPower()" in line:
            task = re.search(r"TAG_CHANGE Entity=GameEntity tag=(TURN|STEP) value=(\w+)", line)
            if task:
                if task[1] == "TURN":
                    self.client_turn, self.client_step = task[2], None
                else:
                    self.client_step = task[2]
            return
        choice_line = re.search(r"GameState\.DebugPrint(EntityChoices|EntitiesChosen)\(\) -\s*(.*)", line)
        if choice_line:
            kind, row = choice_line.groups()
            if row.startswith("id="):
                ident = row.split()[0]
                self.reading_opening = None
                if kind == "EntityChoices":
                    self.choice_count += 1
                    self.gaze = None
                    if (self.gaze_next and "ChoiceType=TARGET" in row and "CountMax=1" in row.split()
                            and self.gaze_next == (row.split()[1:2], self.entities.get(self.game, {}).get("TURN"))):
                        self.gaze = {"id": ident, "targets": [], "sent": False, "owner": self.last_choice["player"]}
                        self.gaze_confirmed = None
                    self.gaze_next = None
                    self.opening_id = ident if "ChoiceType=MULLIGAN" in row else None
                    if self.opening_id:
                        if self.opening_started is None:
                            self.opening_started = time.monotonic()
                            self.mulligan_start = log_instant(line)
                        self.openings[ident] = []
                        size = re.search(r"CountMax=(\d+)", row)
                        if size:
                            self.opening_sizes[ident] = int(size[1])
                    self.choice_id = ident if "ChoiceType=GENERAL" in row else None
                    self.choices.clear()
                    self.reading_pick = False
                else:
                    if self.gaze and ident == self.gaze["id"]:
                        self.gaze["sent"] = True
                        self.gaze["chosen"] = True
                        return
                    self.opening_id = None
                    group = self.openings.pop(ident, None)
                    count = re.search(r"EntitiesCount=(\d+)", row)
                    if group and count:
                        # The client lists kept entities, not the cards returned to deck.
                        self.reading_opening = (group, int(count[1]), set())
                        self.record_opening()
                    self.reading_pick = self.choice_id is not None and ident == self.choice_id
                    if self.reading_pick:
                        self.pick_player = row.split()[1:2]
                        self.reading_pick_id = ident
                        self.choices.clear()
                        self.choice_id = None
            elif self.gaze and row.startswith("Source="):
                source = re.search(r" player=(\d+)\]", row)
                self.gaze["ours"] = bool(source and source[1] == self.gaze["owner"])
            elif row.startswith("Entities["):
                if kind == "EntitiesChosen" and self.reading_opening:
                    self.reading_opening[2].add(self.resolve(row))
                    self.record_opening()
                    return
                if self.gaze:
                    target = self.resolve(row)
                    if kind == "EntitiesChosen" and self.gaze.get("chosen"):
                        self.gaze_confirmed = (self.gaze["id"], target)
                        self.gaze = None
                    elif kind == "EntityChoices" and target and target not in self.gaze["targets"]:
                        self.gaze["targets"].append(target)
                    return
                if kind == "EntityChoices" and self.opening_id:
                    entry = re.search(r"Entities\[(\d+)\]=.*?\bid=(\d+).*? player=(\d+)\]", row)
                    if entry:
                        self.openings[self.opening_id].append((int(entry[1])+1, entry[2], entry[3]))
                    return
                pick = re.search(r"Entities\[(\d+)\]=\[entityName=(.*?) id=\d+ .*?cardId=(\S+) player=(\d+)\]", row)
                if pick:
                    slot, name, card, player = pick.groups()
                    item = dict(slot=int(slot)+1, name=name, card=card, player=player)
                    if kind == "EntityChoices" and self.choice_id:
                        self.choices.append(item)
                    elif kind == "EntitiesChosen" and self.reading_pick:
                        self.last_choice = item
                        self.last_choice_id = self.reading_pick_id
                        if card in ("BE_013t3", "BE_013t6"):
                            self.gaze_next = (self.pick_player, self.entities.get(self.game, {}).get("TURN"))
            return
        if "GameState.DebugPrintGame() - GameType=" in line:
            self.mode = line.split("GameType=", 1)[1].strip()
        if "GameState.DebugPrintGame() - FormatType=" in line:
            self.format = line.split("FormatType=", 1)[1].strip()
        if "GameState.DebugPrintOptions() - " in line:
            self.read_option(line.split("GameState.DebugPrintOptions() - ", 1)[1].strip())
            return
        player = re.search(r"GameState\.DebugPrintGame\(\).*?PlayerID=(\d+),?\s+PlayerName=(.+?)(?:,|$)", line.strip())
        if player and player[1] in self.players:
            self.aliases[player[2]] = self.players[player[1]]
        marker = "GameState.DebugPrintPower() - "
        if marker not in line:
            return
        s = line.split(marker, 1)[1].strip()
        step = re.match(r"BLOCK_START BlockType=(PLAY|ATTACK) Entity=(.*?) EffectCardId=.*? Target=(.*?) SubOption=", s)
        if step:
            event = (self.resolve(step[2]), self.resolve(step[3]) if step[3] != "0" else None)
            branch = re.match(r"\d+", s[step.end():])
            # Reusable powers reorder spent effects. PLAY reports the original index,
            # while SendOption reports the displayed slot used by the decision.
            if branch and self.sent_branch and self.sent_branch[:2] == event:
                event = self.sent_branch
            elif branch:
                event += (int(branch[0]),)
            self.sent_branch = None
            self.action_log.append(event)
        if s.startswith("BLOCK_START BlockType=ATTACK "):
            attack = re.search(r" Entity=(.*?) EffectCardId=.*? Target=(.*?) SubOption=", s)
            if attack:
                self.attacks.append(tuple(self.resolve(ref) for ref in attack.groups()))
        play = re.match(r"BLOCK_START BlockType=PLAY Entity=\[entityName=(.*?) id=\d+ .*?cardId=(\w+) player=(\d+)\]", s)
        if play:
            self.plays.append((play[3], play[2], play[1]))
        if (s.startswith(("BLOCK_START BlockType=PLAY ", "BLOCK_START BlockType=ATTACK ",
                          "HIDE_ENTITY", "CHANGE_ENTITY"))
                or re.search(r" tag=(CURRENT_PLAYER|TURN|ZONE|PLAYSTATE|RESOURCES_USED) value=", s)):
            self.options.clear()
            self.sequence = None
        for desc in re.finditer(r"\[entityName=(.*?) id=\d+ zone=\w+ zonePos=\d+ cardId=(\S+) player=\d+\]", s):
            name, card = desc.groups()
            if name and "UNKNOWN ENTITY" not in name:
                self.names[card] = name
        if s == "CREATE_GAME":
            self.__init__()
            return
        m = re.match(r"GameEntity EntityID=(\d+)", s)
        if m:
            self.game = self.current = m[1]
        elif m := re.match(r"Player EntityID=(\d+) PlayerID=(\d+)", s):
            self.current = m[1]
            self.players[m[2]] = m[1]
        elif m := re.search(r"FULL_ENTITY - Creating ID=(\d+) CardID=(\S*)", s):
            self.current = m[1]
            self.entities[self.current] = {"card": m[2]}
        elif m := re.search(r"(?:SHOW|CHANGE|FULL)_ENTITY - Updating (.+?) CardID=(\S*)$", s):
            self.current = self.resolve(m[1])
            if self.current and m[2]:
                self.entities.setdefault(self.current, {})["card"] = m[2]
        elif m := re.match(r"HIDE_ENTITY - Entity=(.+?) tag=ZONE value=(\w+)", s):
            self.current = None
            key = self.resolve(m[1])
            if key in self.entities:
                self.entities[key].pop("card", None)
                self.entities[key]["ZONE"] = m[2]
        elif m := re.match(r"TAG_CHANGE Entity=(.+) tag=(\w+) value=(\S+)", s):
            self.current = None
            ref, tag, value = m.groups()
            if tag == "TIMEOUT" and value.isdecimal() and int(value) > 0:
                self.turn_seconds = int(value)
            if ref == "GameEntity" and tag == "STEP" and value == "MAIN_ACTION":
                turn = self.entities.get(self.game, {}).get("TURN")
                if turn and turn != self.clock_turn:
                    self.clock_turn, self.clock_start = turn, log_instant(line)
            if tag == "PLAYER_ID" and value in self.players:
                self.aliases[ref] = self.players[value]
            key = self.resolve(ref)
            if key and tag in FIELDS:
                self.entities.setdefault(key, {})[tag] = value
        elif m := re.fullmatch(r"tag=(\w+) value=(\S+)", s):
            if self.current and m[1] in FIELDS:
                self.entities.setdefault(self.current, {})[m[1]] = m[2]
        else:
            self.current = None

    def read_option(self, row):
        if row.startswith("id="):
            self.sent_branch = None
            self.gaze = self.gaze_next = None
            self.end_turn = False
            self.sequence = row
            self.options.clear()
            self.option = self.parent_option = None
            return
        if row.startswith("option "):
            self.option = self.parent_option = None
            if re.search(r"type=END_TURN .*?error=(NONE|INVALID)\b", row):
                self.end_turn = True
            m = re.search(r"type=POWER mainEntity=(.+) error=NONE ", row)
            if m and (key := self.resolve(m[1])):
                self.option = {"source": key, "targets": [], "targeted": False, "index": row.split()[1]}
                self.options.append(self.option)
                self.parent_option = self.option
        elif self.parent_option and row.startswith("subOption "):
            parent = self.parent_option
            if "slots" not in parent:
                self.options.remove(parent)
                parent["slots"] = []
            self.option = None
            # Disabled branches still occupy a slot in the choice panel.
            m = re.match(r"subOption (\d+) entity=\[entityName=(.*?) id=(\d+) .*?cardId=(\S*) .*?\] error=(\S+)", row)
            parent["slots"].append(int(m[1]) if m else None)
            if m and m[5] == "NONE":
                card = m[4] or self.entities.get(m[3], {}).get("card")
                if not card:
                    return
                self.option = dict(source=parent["source"], index=parent["index"], targets=[], targeted=False,
                                   branch=int(m[1]), name=m[2] if m[4] else self.names.get(card, card),
                                   card=card, slots=parent["slots"])
                self.options.append(self.option)
        elif self.option and row.startswith("target "):
            self.option["targeted"] = True
            m = re.search(r"entity=(.+) error=NONE ", row)
            if m and (key := self.resolve(m[1])):
                self.option["targets"].append(key)

    def snapshot(self, side, cards):
        if side == "自动" and self.game:
            if self.local_side is None:
                visible = {e.get("CONTROLLER") for e in self.entities.values()
                           if e.get("ZONE") == "HAND" and e.get("card")}
                if len(visible) == 1 and visible <= self.players.keys():
                    self.local_side = visible.pop()
            if self.local_side is None:
                raise ValueError("正在等待可识别的己方手牌，也可手动选择玩家编号。")
            side = self.local_side
        game = self.entities.get(self.game, {})
        if not self.game or side not in self.players:
            raise ValueError("日志里还没有完整的对局开头。请启用详细日志、重启炉石并开始新对局。")
        if game.get("STATE") == "COMPLETE" or game.get("STEP") == "FINAL_GAMEOVER":
            raise ValueError("最近一局已结束，请在下一局中分析。")
        out = {"我方玩家编号": side, "对局": game, "玩家": {}, "场面及我方手牌": [], "对方手牌数": 0}
        out["双方近期出牌（玩家、卡牌ID、名称）"] = self.plays[-24:]
        out["我方牌库"] = {"张数": 0, "可识别的牌": []}
        out["对方牌库张数"] = 0
        opening = []
        for group in self.openings.values():
            for slot, key, owner in group:
                if owner != side:
                    continue
                entity = self.entities.get(key, {})
                card = entity.get("card", "")
                info = cards.get(card, {})
                if card in ("GAME_005", "GAME_005e") or info.get("name") == "幸运币":
                    continue
                opening.append(dict(slot=slot, name=info.get("name") or self.names.get(card),
                                    cost=info.get("cost"), text=info.get("text","")))
        out["起手换牌"] = opening
        if opening:
            ident = self.opening_for(side)
            if len(self.openings[ident]) < self.opening_sizes.get(ident, 0):
                raise ValueError("正在读取完整起手牌…")
            out["起手顺序"] = {3:"先手",4:"后手（另有幸运币）"}.get(len(opening),"待确认")
        out["对方手牌中已公开的牌"] = []
        if self.last_choice and self.last_choice["player"] == side:
            out["我方最近选牌"] = self.last_choice["name"]
        out["我方待选"] = [dict(c, text=cards.get(c["card"], {}).get("text", ""),
                               cost=cards.get(c["card"], {}).get("cost")) for c in self.choices if c["player"] == side]
        if self.gaze:
            out["凝视目标"] = []
            if self.gaze.get("ours") and self.gaze["owner"] == side and not self.gaze["sent"]:
                out["凝视目标"] = list(self.gaze["targets"])
        for pid, key in self.players.items():
            out["玩家"][pid] = self.entities.get(key, {})
        for key, e in self.entities.items():
            zone = e.get("ZONE")
            if zone == "DECK" and e.get("CONTROLLER") in self.players and e.get("CONTROLLER") != side:
                out["对方牌库张数"] += 1
            if zone == "DECK" and e.get("CONTROLLER") == side:
                out["我方牌库"]["张数"] += 1
                if e.get("card"):
                    out["我方牌库"]["可识别的牌"].append(cards.get(e["card"], {}).get("name", e["card"]))
            if key in self.players.values() or key == self.game:
                continue
            if zone == "HAND" and e.get("CONTROLLER") != side:
                out["对方手牌数"] += 1
                if e.get("card"):
                    out["对方手牌中已公开的牌"].append(cards.get(e["card"], {}).get("name", e["card"]))
                continue
            if zone not in ("HAND", "PLAY", "SECRET") or (zone == "SECRET" and e.get("CONTROLLER") != side):
                continue
            info = cards.get(e.get("card"), {})
            if not info.get("name") and e.get("card") in self.names:
                info = {**info, "name": self.names[e["card"]]}
            out["场面及我方手牌"].append({"实体": key, **{k: info[k] for k in
                ("name", "text", "cost", "attack", "health", "type") if k in info}, **e})
        return out


class Reader:
    def __init__(self, source):
        self.source = source
        self.path = None
        self.offset = 0
        self.board = Board()
        self.capped = False
        self.modified = 0

    def refresh(self):
        path = self.source
        if path.is_dir():
            files = list(path.glob("*/Power.log")) + list(path.glob("Power.log"))
            if not files:
                raise ValueError("尚未找到 Power.log，请检查日志目录或开始对局。")
            path = max(files, key=lambda f: f.stat().st_mtime_ns)
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            self.modified = stat.st_mtime
            if path != self.path or stat.st_size < self.offset:
                self.path, self.offset, self.board = path, 0, Board()
                self.capped = False
            stream.seek(self.offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    break
                if b"Truncating log, which has reached the size limit" in line:
                    self.capped = True
                elif self.capped and b"GameState." in line:
                    self.capped = False
                    self.board = Board()
                self.board.feed(line.decode("utf-8", "replace"))
                self.offset += len(line)
        if self.capped:
            raise ValueError("炉石日志已达到大小上限。请在本局结束后重启炉石，助手会自动接入新日志。")
        return self.board
