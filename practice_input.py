"""Single-action Win32 input experiment for a foreground AI practice match."""
import ctypes
import time
from ctypes import wintypes
import tkinter as tk
from tkinter import ttk


class Mouse(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class Keyboard(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class Payload(ctypes.Union):
    _fields_ = [("mouse", Mouse), ("keyboard", Keyboard)]


class Input(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("data", Payload)]


def send(hwnd, events):
    u = ctypes.windll.user32
    if u.GetForegroundWindow() != u.GetAncestor(hwnd, 2):
        raise OSError("目标窗口已失去焦点")
    batch = (Input * len(events))(*events)
    if u.SendInput(len(batch), batch, ctypes.sizeof(Input)) != len(batch):
        raise OSError("Windows 未完整接收输入")


def click(hwnd, point):
    u = ctypes.windll.user32
    position = wintypes.POINT(*point)
    if not u.ClientToScreen(hwnd, ctypes.byref(position)):
        raise ctypes.WinError()
    u.WindowFromPoint.argtypes = [wintypes.POINT]
    if u.GetAncestor(u.WindowFromPoint(position), 2) != u.GetAncestor(hwnd, 2):
        raise OSError("目标位置被其他窗口遮挡")
    if u.GetForegroundWindow() != u.GetAncestor(hwnd, 2) or not u.SetCursorPos(position.x, position.y):
        raise OSError("无法在目标窗口定位鼠标")
    send(hwnd, [Input(0, Payload(mouse=Mouse(flags=f))) for f in (2, 4)])


def press(hwnd, key):
    send(hwnd, [Input(1, Payload(keyboard=Keyboard(vk=key, flags=f))) for f in (0, 2)])


class PracticeInput:
    def __init__(self, root):
        self.root = root
        self.info = tk.StringVar()
        ttk.Label(root, textvariable=self.info, wraplength=386).pack(anchor="w", padx=12)
        self.points = {}
        self.previous = set()
        self.sent = None
        self.surface = None
        self.pending = None

    def acknowledge(self, board):
        if self.pending is None:
            return
        history, start, pair, deadline = self.pending
        if history is board.attacks and pair in history[start:]:
            self.info.set("日志已确认：己方英雄攻击了指定的敌方英雄。")
        elif history is not board.attacks or time.monotonic() >= deadline:
            self.info.set("未收到匹配的攻击回执；本次操作已停止。")
        else:
            return
        self.pending = None

    def update(self, board, state, actions):
        if board.mode.upper() not in ("GT_VSAI", "GT_VS_AI"):
            self.points.clear()
            self.info.set("")
            return
        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        title = ctypes.create_unicode_buffer(180)
        u.GetWindowTextW(hwnd, title, len(title))
        if title.value not in {"炉石传说", "爐石戰記", "Hearthstone"}:
            return
        cls = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(hwnd, cls, len(cls))
        if cls.value != "UnityWndClass":
            return
        rect = wintypes.RECT()
        if not u.GetClientRect(hwnd, ctypes.byref(rect)):
            return
        surface = (hwnd, rect.right, rect.bottom)
        if surface != self.surface:
            self.surface = surface
            self.points.clear()
        keys = {key for key in (0x77, 0x78, 0x79) if u.GetAsyncKeyState(key) & 0x8000}
        tapped = keys - self.previous
        self.previous = keys
        if not self.info.get():
            self.info.set("练习局试验：指向己方英雄按 F8，敌方英雄按 F9，F10 尝试一次英雄攻击。")
        for key in tapped.intersection((0x77, 0x78)):
            point = wintypes.POINT()
            if u.GetCursorPos(ctypes.byref(point)) and u.ScreenToClient(hwnd, ctypes.byref(point)):
                if 0 <= point.x < rect.right and 0 <= point.y < rect.bottom:
                    self.points[key] = (point.x, point.y)
                    self.info.set("已记录" + ("己方" if key == 0x77 else "敌方") + "英雄位置")
        if 0x79 not in tapped:
            return
        signature = (id(board), board.sequence, state["对局"].get("TURN"))
        if self.pending or signature == self.sent or len(self.points) != 2 or not actions:
            self.info.set("请核对两处坐标，并等待新的可执行动作。")
            return
        side = state["我方玩家编号"]
        heroes = {e["实体"]: e for e in state["场面及我方手牌"] if e.get("ZONE") == "PLAY" and e.get("type") == "HERO"}
        for option in board.options:
            source = heroes.get(option["source"])
            if not source or source.get("CONTROLLER") != side:
                continue
            for target in option["targets"]:
                enemy = heroes.get(target)
                if not enemy or enemy.get("CONTROLLER") == side:
                    continue
                expected = f"我方场上 {source.get('name')} → 敌方场上 {enemy.get('name')}"
                if actions[0] != expected:
                    continue
                self.sent = signature
                click(hwnd, self.points[0x77])
                time.sleep(0.10)
                click(hwnd, self.points[0x78])
                self.pending = (board.attacks, len(board.attacks), (option["source"], target), time.monotonic() + 3)
                self.info.set("已发送点击，等候攻击日志确认…")
                return
        self.info.set("当前首选动作不是英雄攻击敌方英雄。")
