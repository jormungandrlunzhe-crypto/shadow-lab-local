"""Operate a named foreground game using client-area pixel coordinates."""
import argparse
import ctypes
import time
from ctypes import wintypes

from practice_input import Input, Mouse, Payload, send


u = ctypes.windll.user32
u.GetForegroundWindow.restype = wintypes.HWND
u.WindowFromPoint.argtypes = [wintypes.POINT]
u.WindowFromPoint.restype = wintypes.HWND
u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
u.GetAncestor.restype = wintypes.HWND


class VirtualMouse:
    def __init__(self, title):
        self.hwnd = u.GetForegroundWindow()
        actual = ctypes.create_unicode_buffer(512)
        u.GetWindowTextW(wintypes.HWND(self.hwnd), actual, len(actual))
        if not title or actual.value != title:
            raise ValueError("请先将目标游戏切到前台")

    def bounds(self):
        if u.GetForegroundWindow() != self.hwnd:
            raise ValueError("目标窗口已失去焦点")
        rect = wintypes.RECT()
        origin = wintypes.POINT()
        hwnd = wintypes.HWND(self.hwnd)
        if not u.GetClientRect(hwnd, ctypes.byref(rect)) or not u.ClientToScreen(hwnd, ctypes.byref(origin)):
            raise ctypes.WinError()
        return origin.x, origin.y, rect.right, rect.bottom

    def move(self, x, y):
        left, top, width, height = self.bounds()
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("坐标超出游戏客户区")
        point = wintypes.POINT(left + x, top + y)
        if u.GetAncestor(u.WindowFromPoint(point), 2) != self.hwnd:
            raise ValueError("目标位置已被遮挡")
        if not u.SetCursorPos(point.x, point.y):
            raise ctypes.WinError()

    def action(self, start, end=None):
        self.move(*start)
        down, up = [Input(0, Payload(mouse=Mouse(flags=f))) for f in (2, 4)]
        if end is None:
            send(self.hwnd, [down, up])
            return
        _, _, w, h = self.bounds()
        if not (0 <= end[0] < w and 0 <= end[1] < h):
            raise ValueError("拖动终点超出游戏客户区")
        send(self.hwnd, [down])
        try:
            for step in range(1, 21):
                time.sleep(0.015)
                self.move(*(round(a + (b-a)*step/20) for a, b in zip(start, end)))
        finally:
            if u.SendInput(1, ctypes.byref(up), ctypes.sizeof(Input)) != 1:
                raise OSError("Windows 未接收鼠标释放事件")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", required=True, help="目标前台窗口的完整标题")
    parser.add_argument("--focus", action="store_true", help="操作前激活指定窗口")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("size")
    for name, count in (("move", 2), ("click", 2), ("drag", 4)):
        commands.add_parser(name).add_argument("coords", nargs=count, type=int)
    commands.add_parser("capture").add_argument("png")
    args = parser.parse_args()
    u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    if args.focus:
        u.FindWindowW.restype = wintypes.HWND
        handle = u.FindWindowW(None, args.title)
        if handle:
            u.ShowWindow(wintypes.HWND(handle), 9) if u.IsIconic(wintypes.HWND(handle)) else None
            u.SetForegroundWindow(wintypes.HWND(handle))
            time.sleep(.15)
    mouse = VirtualMouse(args.title)
    if args.action == "size":
        print(mouse.bounds())
    elif args.action == "capture":
        from PIL import ImageGrab
        x, y, w, h = mouse.bounds()
        ImageGrab.grab((x, y, x+w, y+h), all_screens=True).save(args.png, "PNG")
    elif args.action == "move":
        mouse.move(*args.coords)
    else:
        mouse.action(args.coords[:2], args.coords[2:] or None)


if __name__ == "__main__":
    main()
