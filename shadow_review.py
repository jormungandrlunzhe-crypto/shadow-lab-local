"""Offline Shadow Lab viewer. No game input or model dependencies."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText
from shadow_archive import LIBRARY, import_log, read_game

RESULTS = {"WON":"胜利", "LOST":"失败", "TIED":"平局", None:"未记录结局"}


def describe(frame, previous=None):
    s = frame["state"]
    side = s["我方玩家编号"]
    rows = s["场面及我方手牌"]
    by_id = {e["实体"]: e for e in (previous or frame)["state"]["场面及我方手牌"] + rows}

    def label(key):
        e = by_id.get(key, {})
        owner = ("我方" if e["CONTROLLER"] == side else "对方") if "CONTROLLER" in e else ""
        return f'{owner}{e.get("name") or e.get("card") or "实体"} #{key}'

    yield "title", f'{frame["stamp"]}    回合 {s["对局"].get("TURN", "—")}    ·    对方手牌 {s["对方手牌数"]}    ·    我方牌库 {s["我方牌库"]["张数"]}'
    if frame.get("opening_actual"):
        yield "event", "实际换牌    " + frame["opening_actual"]
    for src, dst, *branch in frame["events"]:
        choice = f" → 第{branch[0]+1}项" if branch else ""
        yield "event", "日志动作    " + label(src) + choice + (" → " + label(dst) if dst else "")
    for own, zone, title in [(False,"PLAY","对方场面"),(True,"PLAY","我方场面"),(True,"HAND","我方手牌"),(True,"SECRET","我方奥秘")]:
        cards = [e for e in rows if (e.get("CONTROLLER")==side)==own and e.get("ZONE")==zone]
        if not cards and zone=="SECRET":
            continue
        yield "head", title
        for e in sorted(cards,key=lambda e:int(e.get("ZONE_POSITION",0))):
            atk = e.get("ATK", e.get("attack",0))
            hp = int(e.get("HEALTH",e.get("health",0)) or 0)-int(e.get("DAMAGE",0))
            stats = f'{atk}/{hp}' if "HEALTH" in e or "health" in e else ""
            if e.get("ARMOR"):
                stats += f'  护甲 {e["ARMOR"]}'
            cost = str(e.get("COST",e.get("cost","?"))) + "费  " if zone=="HAND" else ""
            tags = " ".join(v for k,v in [("TAUNT","嘲讽"),("DIVINE_SHIELD","圣盾"),("FROZEN","冻结"),("STEALTH","潜行")] if e.get(k)=="1")
            yield "", f'{cost}{e.get("name") or e.get("card") or "未知"}   {stats}   {tags}   #{e["实体"]}'
        if not cards:
            yield "", "—"
    for reply in frame["replies"]:
        timing = f'{reply["ms"]} ms' if reply["ms"] is not None else "计划复用"
        yield "head", ("已过期 · " if reply["stale"] else "") + timing
        yield "", reply["answer"]
    if frame["actions"]:
        yield "head", "候选动作 · 本地规则生成，非实际出牌"
        for i, action in enumerate(frame["actions"],1):
            yield "", f"{i}.  {action}"


class Viewer:
    def __init__(self, root):
        self.root = root
        root.title("Shadow Lab  /  离线复盘")
        root.geometry("1020x720")
        root.minsize(720,440)
        root.configure(bg="#102032")
        top = ttk.Frame(root,padding=12)
        top.pack(fill="x")
        self.games = ttk.Combobox(top,state="readonly",width=52)
        self.games.pack(side="left",fill="x",expand=True)
        self.games.bind("<<ComboboxSelected>>",self.load)
        ttk.Button(top,text="刷新",command=self.refresh).pack(side="left",padx=6)
        ttk.Button(top,text="导入 Power.log",command=self.choose).pack(side="left")
        self.info = tk.Label(root,bg="#102032",fg="#7ee0ce",font=("Microsoft YaHei UI",11),anchor="w",padx=16,pady=10)
        self.info.pack(fill="x")
        self.only = tk.BooleanVar()
        ttk.Checkbutton(top,text="仅看有候选的局面",variable=self.only,command=self.filter).pack(side="left",padx=8)
        left = ttk.Frame(root)
        left.pack(side="left",fill="y")
        self.listing = tk.Listbox(left,width=31,font=("Microsoft YaHei UI",10),exportselection=False,
                                  bg="#172b40",fg="#dde6f2",selectbackground="#106960",borderwidth=0,highlightthickness=0)
        bar = ttk.Scrollbar(left,command=self.listing.yview)
        bar.pack(side="right",fill="y")
        self.listing.configure(yscrollcommand=bar.set)
        self.listing.pack(fill="both",expand=True)
        self.listing.bind("<<ListboxSelect>>",self.show)
        self.body = ScrolledText(root,wrap="word",padx=18,pady=12,font=("Microsoft YaHei UI",11),
                                 bg="#f5f7fa",fg="#172b40",spacing3=4,borderwidth=0,state="disabled")
        self.body.pack(fill="both",expand=True)
        for tag,color in [("title","#12528c"),("head","#087065"),("event","#a54a15")]:
            self.body.tag_configure(tag,foreground=color,font=("Microsoft YaHei UI",12,"bold"),spacing1=9)
        self.frames = []
        self.refresh()

    def choose(self):
        path = filedialog.askopenfilename(filetypes=[("炉石日志","*.log")])
        if path:
            try:
                files = import_log(path)
                if not files:
                    messagebox.showinfo("导入","未找到可识别的对局。")
                self.refresh()
            except (OSError,ValueError,KeyError) as exc:
                messagebox.showerror("导入失败",str(exc))

    def refresh(self):
        self.paths = sorted(LIBRARY.glob("*.jsonl"),reverse=True)
        self.games["values"] = [p.stem for p in self.paths]
        if self.paths:
            self.games.current(0)
            self.load()
        else:
            self.info.config(text="暂无回放，请导入 Power.log。")

    def load(self,event=None):
        try:
            h,self.frames,result = read_game(self.paths[self.games.current()])
            self.info.config(text=f'{h["source"]}    /    {h["mode"]}    /    {RESULTS.get(result,"结果未知")}    /    {len(self.frames)} 个局面')
        except (OSError,ValueError,KeyError) as exc:
            self.frames = []
            self.info.config(text=f"无法读取回放 · {exc}")
        self.filter()

    def filter(self):
        self.listing.delete(0,"end")
        self.indices = []
        for i,f in enumerate(self.frames):
            if self.only.get() and not f["actions"]:
                continue
            self.indices.append(i)
            tag = "动作" if f["events"] else "候选" if f["actions"] else "场面"
            self.listing.insert("end",f'  {f["stamp"]}    回合 {f["state"]["对局"].get("TURN","—"):>2}    {tag}')
        self.listing.selection_set(0)
        self.listing.activate(0)
        self.listing.yview_moveto(0)
        self.show()

    def show(self,event=None):
        self.body.config(state="normal")
        self.body.delete("1.0","end")
        if self.listing.curselection():
            i = self.indices[self.listing.curselection()[0]]
            for tag,text in describe(self.frames[i],self.frames[i-1] if i else None):
                self.body.insert("end",text+"\n",tag)
        else:
            self.body.insert("end","没有符合条件的局面。")
        self.body.yview_moveto(0)
        self.body.config(state="disabled")


if __name__ == "__main__":
    window = tk.Tk()
    Viewer(window)
    window.mainloop()
