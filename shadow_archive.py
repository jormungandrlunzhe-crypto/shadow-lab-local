"""Local, append-only Shadow Lab archives. One file per observed game."""
from datetime import datetime
import json
from pathlib import Path
import time
from uuid import uuid4

from shadow_state import Board, ROOT, load_cards
from shadow_decisions import decisions, opening_options

LIBRARY = ROOT / "replays"


class Recorder:
    def __init__(self, folder=LIBRARY, source="live"):
        self.folder = Path(folder)
        self.source = source
        self.status = "等待对局"
        self.token = self.path = None
        self.requests = {}
        self.failed = False

    def write(self, kind, **data):
        if not self.path or self.failed:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf8") as stream:
                stream.write(json.dumps(dict(kind=kind, **data), ensure_ascii=False) + "\n")
        except OSError as exc:
            self.failed = True
            self.status = f"记录失败 · {exc.strerror}"
            if self.source != "live":
                raise

    def frame(self, board, epoch, state, actions, refs, stamp=None):
        now = datetime.now()
        if self.token is not board.game_token:
            self.token = board.game_token
            self.requests.clear()
            self.failed = False
            self.count = self.cursor = 0
            self.side = state["我方玩家编号"]
            self.path = self.folder / f"{now:%Y%m%d-%H%M%S-%f}-{uuid4().hex[:8]}.jsonl"
            self.write("header", schema=1, source=self.source, mode=board.mode,
                       format=board.format, created=now.isoformat(timespec="seconds"))
        self.count += 1
        self.write("frame", epoch=epoch, stamp=stamp or now.strftime("%H:%M:%S"),
                   state=state, actions=actions, refs=refs, events=board.action_log[self.cursor:])
        self.cursor = len(board.action_log)
        if not self.failed:
            self.status = f"已记录 {self.count} 个局面"

    def request(self, epoch, coaching=None, **metadata):
        self.requests[epoch] = time.monotonic()
        self.write("request", epoch=epoch, coaching=coaching, **metadata)

    def reply(self, epoch, answer, done, stale):
        start = self.requests.get(epoch)
        elapsed = round((time.monotonic()-start)*1000) if start is not None else None
        self.write("reply", epoch=epoch, answer=answer, done=done, stale=stale, ms=elapsed)
        if done:
            self.requests.pop(epoch, None)

    def finish(self, board):
        if self.token is not board.game_token or not self.path:
            return
        player = board.entities.get(board.players.get(self.side), {})
        self.write("end", result=player.get("PLAYSTATE"), events=board.action_log[self.cursor:],
                   format=board.format, mode=board.mode, opening=board.opening_results.get(self.side))
        self.path = None
        if not self.failed:
            self.status = "本局已保存"


def read_game(path):
    frames = {}
    result = None
    with Path(path).open("rb") as stream:
        header = json.loads(stream.readline())
        if header.get("schema") != 1:
            raise ValueError("不支持的回放版本")
        for raw in stream:
            if not raw.endswith(b"\n"):
                break  # A live writer may still be appending this record.
            row = json.loads(raw)
            kind = row["kind"]
            if kind == "frame":
                frames[row["epoch"]] = dict(row, replies=[])
            elif kind == "submitted":
                frames[row["epoch"]].setdefault("submitted", []).append(row)
            elif kind == "request":
                frame = frames[row["epoch"]]
                if row.get("coaching"):
                    frame["coaching"] = row["coaching"]
                if "checks" in row:
                    frame["checks"] = row["checks"]
                    frame["versions"] = [row.get("hand"), row.get("policy")]
            elif kind == "hand_guard":
                frames[row["epoch"]].setdefault("guards", []).append(row)
            elif kind == "reply":
                frames[row["epoch"]]["replies"].append(row)
            elif kind == "end":
                if frames:
                    frames[next(reversed(frames))]["end_events"] = row.get("events", [])
                kept = row.get("opening")
                if kept:
                    for frame in frames.values():
                        cards = frame["state"].get("起手换牌", [])
                        if cards and all(str(c["slot"]) in kept for c in cards):
                            for label, slots in opening_options(cards).items():
                                if all(kept[str(c["slot"])] == (c["slot"] not in slots) for c in cards):
                                    frame["opening_actual"] = label
                                    break
                # GameType and FormatType can arrive after the first frame.
                for field in ("format", "mode"):
                    if not header.get(field) and row.get(field):
                        header[field] = row[field]
                result = row.get("result") or "UNKNOWN"
    return header, list(frames.values()), result


def import_log(path, folder=LIBRARY):
    """Sample complete option/choice groups, turn changes and observed plays."""
    board, cards = Board(), load_cards()
    writer = Recorder(folder, Path(path).parent.name)
    files = []
    last = None
    epoch = 0

    def capture(stamp):
        nonlocal last, epoch
        if not board.game:
            return
        refs = {}
        try:
            state, actions = decisions(board, cards, refs)
        except ValueError:
            return
        key = (board.game_token, len(board.action_log), board.sequence, actions,
               json.dumps(state, ensure_ascii=False))
        if last == key:
            return
        last = key
        epoch += 1
        writer.frame(board, epoch, state, actions, refs, stamp)
        if not files or files[-1] != writer.path:
            files.append(writer.path)

    pending = None
    with Path(path).open(encoding="utf8", errors="replace") as stream:
        for line in stream:
            if not line.endswith("\n") or "GameState.DebugPrint" not in line:
                continue
            stamp = line.split(maxsplit=2)[1].split(".")[0]
            group = next((x for x in ("Options", "EntityChoices", "EntitiesChosen")
                          if f"GameState.DebugPrint{x}()" in line), None)
            if pending and (group != pending[0] or "() - id=" in line):
                capture(pending[1])
                pending = None
            board.feed(line)
            if group:
                pending = group, stamp
            elif "tag=STATE value=COMPLETE" in line or "tag=STEP value=FINAL_GAMEOVER" in line:
                writer.finish(board)
            elif "tag=TURN value=" in line or "BLOCK_START BlockType=PLAY " in line or "BLOCK_START BlockType=ATTACK " in line:
                capture(stamp)
    if pending:
        capture(pending[1])
    return files
