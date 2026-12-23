"""Ordered, public-state draw scenarios. Values are pre-mitigation baselines."""


def project(hand, limit, deck, fatigue, hp, steps):
    """Each step is (operation, count). Stop before any post-lethal recovery."""
    burned = lost = damage = 0
    hits = []
    for op,n in steps:
        if hp is not None and hp <= 0:
            break
        if op == "play":
            hand = max(0, hand-n)
        elif op == "armor":
            if hp is not None:
                hp += n
        elif op == "generate":
            gained = min(n, max(0, limit-hand))
            lost += n-gained
            hand += gained
        elif op == "draw":
            taken = min(n, deck)
            deck -= taken
            gained = min(taken, max(0, limit-hand))
            burned += taken-gained
            hand += gained
            for _ in range(n-taken):
                fatigue += 1
                damage += fatigue
                hits.append(fatigue)
                if hp is not None:
                    hp -= fatigue
                    if hp <= 0:
                        break
        else:
            raise ValueError(op)
    return {"手牌":hand, "牌库":deck, "爆牌":burned, "生成溢出":lost,
            "疲劳逐次":hits, "疲劳伤害":damage, "剩余血甲":hp}


def draw_checks(state):
    side = state.get("我方玩家编号")
    entities = state.get("场面及我方手牌", [])
    info = state.get("战局评估", {})
    result = {}
    for pid, player in state.get("玩家", {}).items():
        own = pid == side
        deck = state.get("我方牌库", {}).get("张数") if own else state.get("对方牌库张数")
        if deck is None:
            continue
        hand = (sum(c.get("ZONE") == "HAND" and c.get("CONTROLLER") == pid for c in entities)
                if own else state.get("对方手牌数", 0))
        limit = int(player.get("MAXHANDSIZE") or 10)
        fatigue = int(player.get("FATIGUE") or 0)
        hp = info.get("我方英雄有效生命" if own else "敌方英雄有效生命") or None
        args = hand,limit,deck,fatigue,hp
        natural = project(*args, [("draw",1)])
        data = {"手牌":hand,"上限":limit,"牌库":deck,"已疲劳":fatigue,
                "若直接自然抽一张":natural}
        scenarios = {}
        if deck <= 4 or hand >= limit-1:
            for n in (2,3,4):
                scenarios[f"直接连抽{n}"] = [("draw",n)]
        for c in entities:
            mine = c.get("CONTROLLER") == pid
            card = c.get("card")
            if c.get("ZONE") == "PLAY" and c.get("SILENCED") != "1":
                if card == "CAP_004" and not mine:
                    scenarios["对方特工亡语一次"] = [("draw",2)]
                    scenarios["若对方特工亡语两次"] = [("draw",4)]
                if card == "CORE_DMF_067":
                    scenarios["商贩亡语一次"] = [("draw",1)]
                if card == "FIR_907" and mine:
                    level = 1 + int(c.get("DAMAGE") or 0)
                    scenarios[f"地标若按已损耐久推算为{level}级"] = [("armor",level),("draw",level)]
            if not own or not mine or c.get("ZONE") != "HAND":
                continue
            if card == "MEND_043":
                unit = [("draw",1),("armor",3)]
                scenarios["根心一次"] = [("play",1)] + unit
                scenarios["根心若重复"] = [("play",1)] + unit*2
            elif card == "BE_802":
                scenarios["死亡绽放"] = [("play",1),("generate",2)]
            elif card == "CORE_EX1_154":
                scenarios["愤怒抽牌分支"] = [("play",1),("draw",1)]
            elif card == "CORE_DMF_067":
                scenarios["商贩战吼"] = [("play",1),("draw",1)]
        risks = {}
        for name,steps in scenarios.items():
            now = project(*args, steps)
            later = project(*args, steps+[("draw",1)])
            if later["爆牌"] or later["生成溢出"] or later["疲劳伤害"]:
                risks[name] = [now["爆牌"],now["生成溢出"],now["疲劳伤害"],now["剩余血甲"],
                               later["爆牌"],later["疲劳伤害"],later["剩余血甲"]]
        if risks:
            data["风险情景"] = risks
        result["我方" if own else "对方"] = data
    if not result:
        return {}
    result["列"] = "当下爆牌、生成溢出、疲劳伤害、余血甲；若再自然抽一张的累计爆牌、累计疲劳伤害、余血甲。"
    result["前提"] = "各行独立试算，按原始伤害到致死即停。未计减免、免疫、额外触发及其他操作。牌在手不代表可打。"
    return result
