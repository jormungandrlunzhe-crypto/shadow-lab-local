import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from shadow_decisions import decisions
from shadow_archive import Recorder
import ctypes
from shadow_plan import CHECK_VERSION
import time
import tkinter as tk
from practice_input import PracticeInput
from shadow_input import DirectInput, HAND_VERSION
from tkinter import ttk
from battlenet_shadow import foreground_programs

from shadow_state import DEFAULT, Reader, load_cards


def main():
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, "Local\\HearthstoneShadowPlay")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        return
    root = tk.Tk()
    trace = logging.getLogger("shadow")
    trace.setLevel(logging.INFO)
    handler = RotatingFileHandler(Path(__file__).with_name("shadow-status.log"), maxBytes=200000, backupCount=1, encoding="utf8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    trace.addHandler(handler)
    trace.info("listener started hand=%s checks=%s", HAND_VERSION, CHECK_VERSION)
    root.title(f"Shadow Lab · {CHECK_VERSION} · 手牌 {HAND_VERSION}")
    root.attributes("-topmost", True)
    root.geometry(f"440x380+{max(0, root.winfo_screenwidth()-450)}+50")
    visible = True
    reader, cards = Reader(DEFAULT), None
    last_client = time.monotonic()
    output = tk.StringVar(value="等待读取对局…")
    heartbeat = tk.StringVar()
    archive = Recorder()
    status = tk.StringVar(value="只读记录 · 等待对局")
    ttk.Label(root, textvariable=status).pack(anchor="w", padx=12)
    controls = PracticeInput(root)
    direct = DirectInput(archive.folder / "手牌保护.json")
    auto = tk.BooleanVar(value=False)
    def toggle_input():
        direct.reset()
    ttk.Checkbutton(root, text="启用游戏输入（含标准天梯和休闲自动操作）", variable=auto, command=toggle_input).pack(anchor="w", padx=12)
    ttk.Label(root, textvariable=heartbeat).pack(anchor="w", padx=12)
    ttk.Label(root, textvariable=output, wraplength=388, justify="left").pack(anchor="nw", padx=12, pady=12)
    last = None
    epoch = 0
    started = time.time()
    def poll():
        nonlocal last, epoch, visible, started, cards, last_client
        refs = {}
        actions = []
        state = {}
        try:
            programs = foreground_programs()
        except OSError:
            direct.reset()
            last = None
            root.after(2000, poll)
            return
        running = "hearthstone.exe" in programs
        if running or programs.intersection({"battle.net.exe", "battle.net launcher.exe"}):
            last_client = time.monotonic()
        elif time.monotonic() - last_client > 8:
            root.destroy()
            return
        if not running:
            direct.reset()
            started = time.time()
            if visible:
                root.withdraw()
                visible = False
                epoch += 1
                last = None
            root.after(1500, poll)
            return
        try:
            board = reader.refresh()
            if auto.get():
                controls.acknowledge(board)
            if board.game and cards is None:
                cards = load_cards()
            state, actions = decisions(board, cards, refs)
            signature = (board.game_token, board.choice_count, board.sequence, len(board.action_log),
                         json.dumps(state, ensure_ascii=False, sort_keys=True), tuple(actions))
            message = ("本地优先尝试\n" + actions[0] + "\n其他候选\n" + "\n".join(actions[1:4])) if actions else "等待下一组可操作的牌或目标…"
            if state["起手换牌"]:
                message = "开局换牌 · " + state.get("起手顺序","") + "（从左到右）\n" + (
                    ("本地建议 · " + actions[0]) if actions else "正在识别起手牌…")
            elif auto.get() and board.mode in ("GT_VSAI", "GT_VS_AI"):
                controls.update(board, state, actions)
            if "凝视目标" in state:
                message = "克苏恩的凝视 · 指定敌方随从\n" + "\n".join(actions)
            elif state["我方待选"]:
                message = "发现 / 选牌\n" + "\n".join(actions)
            elif state.get("我方最近选牌"):
                message += "\n最近选取：" + state["我方最近选牌"]
        except (ValueError, OSError) as exc:
            signature = str(exc)
            message = signature
        game = reader.board.entities.get(reader.board.game, {})
        active = bool(reader.board.game and game.get("STATE") != "COMPLETE"
                      and game.get("STEP") != "FINAL_GAMEOVER")
        show = (active or reader.capped) and (visible or reader.modified >= started - 90)
        if not reader.path:
            show = True
        if show != visible:
            (root.deiconify if show else root.withdraw)()
            visible = show
        if reader.modified:
            stamp = time.strftime("%H:%M:%S", time.localtime(reader.modified))
            age = max(0, int(time.time() - reader.modified))
            heartbeat.set(f"最近日志 {stamp} · 距今 {age} 秒")
        # Only the UI writes the archive, including dispatches made by the worker.
        for token, version, label, attempt in direct.take_submissions():
            if token is archive.token:
                archive.write("submitted",epoch=version,label=label,attempt=attempt)
        for token, version, detail in direct.take_guards():
            if token is archive.token:
                archive.write("hand_guard",epoch=version,hand=HAND_VERSION,detail=detail)
        if reader.board.game and not active:
            archive.finish(reader.board)
        if signature != last:
            last = signature
            epoch += 1
            if visible and active and state:
                archive.frame(reader.board, epoch, state, actions, refs)
            output.set(message)
        with direct.lock:
            direct.frame = None
            if (visible and active and auto.get() and actions and not reader.capped
                    and reader.board.format == "FT_STANDARD" and reader.board.mode in ("GT_RANKED", "GT_CASUAL")):
                board = reader.board
                key = (board.game_token, board.choice_count, board.sequence, game.get("TURN"),
                       board.opening_for(state["我方玩家编号"]), board.gaze["id"] if board.gaze else board.choice_id if state["我方待选"] else None)
                direct.bind_commands(epoch, key, reader.path, reader.offset, state, actions, refs, len(board.action_log))
            if auto.get():
                direct.reconcile(reader.board)
        mode = "只读记录"
        if auto.get():
            mode = direct.notice or "游戏输入已启用"
        status.set(mode + " · " + archive.status)
        if auto.get() and actions:
            direct.execute(epoch, 1)
        root.after(220, poll)

    def callback_error(kind, value, tb):
        direct.reset()
        trace.error("poll callback", exc_info=(kind,value,tb))
        output.set("监听遇到错误，正在恢复：" + str(value)[:80])
        root.after(1000, poll)
    root.report_callback_exception = callback_error
    root.after(0, poll)
    root.mainloop()


if __name__ == "__main__":
    main()
