from itertools import combinations
from shadow_draw import draw_checks

END_TURN = "结束回合，保留手中资源"


def opening_options(opening):
    """Map each full opening choice to its left-to-right replacement slots."""
    cards = sorted(opening, key=lambda c: c["slot"])
    if (len(cards) not in (3, 4) or any(not c.get("name") for c in cards)
            or [c["slot"] for c in cards] != list(range(1, len(cards)+1))):
        return {}
    preferred = {c["slot"] for c in cards if (c.get("cost") or 0) >= 4}
    masks = [m for n in range(len(cards)+1) for m in combinations(range(1,len(cards)+1),n)]
    masks.sort(key=lambda m: len(set(m) ^ preferred))
    def names(mask, replace):
        return "、".join(f'第{c["slot"]}张{c["name"]}' for c in cards
                        if (c["slot"] in mask) == replace) or "无"
    return {"换掉：" + names(m,True) + "；保留：" + names(m,False): m for m in masks}


def decisions(board, cards, refs=None):
    state = board.snapshot("自动", cards)
    opening = state["起手换牌"]
    if opening:
        return state, list(opening_options(opening))
    if state["我方待选"]:
        state["抽牌推演"] = draw_checks(state)
        return state, [f'第{c["slot"]}项 · {c["name"]}' for c in state["我方待选"]]
    side = state["我方玩家编号"]
    entities = {e["实体"]: e for e in state["场面及我方手牌"]}
    if "凝视目标" in state:
        candidates = []
        for key in state["凝视目标"]:
            c = entities.get(key, {})
            if (c.get("ZONE") != "PLAY" or c.get("CONTROLLER") not in ({"1","2"} - {side})
                    or c.get("CARDTYPE", c.get("type")) != "MINION" or not c.get("ZONE_POSITION")):
                continue
            label = f'克苏恩的凝视 → 敌方场上第{c["ZONE_POSITION"]}位 {c.get("name") or key}（实体{key}）'
            if refs is not None:
                refs[label] = ("gaze", key)
            candidates.append(label)
        return state, candidates
    actions = []
    own = [e for e in entities.values() if e.get("CONTROLLER") == side]
    enemy = [e for e in entities.values() if e.get("CONTROLLER") != side]

    def stat(e, key, fallback):
        try:
            return int(e.get(key, e.get(fallback, 0)))
        except (TypeError, ValueError):
            return 0

    def life(e):
        return stat(e, "HEALTH", "health") - stat(e, "DAMAGE", "") + stat(e, "ARMOR", "")

    hero = next((e for e in own if e.get("type") == "HERO" and e.get("ZONE") == "PLAY"), {})
    pressure = sum(stat(e, "ATK", "attack") for e in enemy if e.get("ZONE") == "PLAY" and e.get("type") == "MINION")
    def active(e):
        return e.get("ZONE") == "PLAY" and not any(
            stat(e, key, "") for key in ("DORMANT", "CANT_ATTACK", "FROZEN"))

    def swings(e):
        return 2 if e.get("WINDFURY") == "1" else 1

    # Keep raw board attack for historical comparisons. Estimate the next
    # attack window separately, before taunts, wake-ups or other triggers.
    potential = sum(stat(e, "ATK", "attack") * swings(e) for e in enemy
                    if e.get("type") == "MINION" and active(e))
    face = next((e for e in enemy if e.get("type") == "HERO" and e.get("ZONE") == "PLAY"), {})
    weapon = 0
    for e in enemy:
        if e.get("type") == "WEAPON" and active(e) and active(face):
            durability = stat(e, "DURABILITY", "HEALTH") if "DURABILITY" in e else stat(e, "HEALTH", "health")
            remaining = durability - stat(e, "DAMAGE", "")
            weapon += stat(e, "ATK", "attack") * min(max(0, remaining), max(swings(e), swings(face)))
    danger = bool(hero and potential + weapon >= life(hero))
    state["战局评估"] = {"对方场上随从总攻击": pressure, "我方英雄有效生命": life(hero),
                       "敌方现有随从和武器潜在攻击（未扣嘲讽）": potential + weapon,
                       "其中武器攻击": weapon,
                       "我方剩余场位": max(0, 7 - sum(e.get("ZONE") == "PLAY" and
                           e.get("type", e.get("CARDTYPE")) in ("MINION", "LOCATION") for e in own))}

    def label(entity):
        position = entity.get("ZONE_POSITION", "0")
        area = "手牌" if entity.get("ZONE") == "HAND" else "场上"
        owner = "我方" if entity.get("CONTROLLER") == side else "敌方"
        slot = f"第{position}位" if position != "0" else ""
        return owner + area + slot + " " + (entity.get("name") or entity.get("card") or "实体" + entity["实体"])

    hitters = {}
    if face and face.get("IMMUNE") != "1":
        for option in board.options:
            attacker = entities.get(option["source"], {})
            if ("branch" not in option and face["实体"] in option["targets"] and attacker.get("CONTROLLER") == side
                    and attacker.get("ZONE") == "PLAY" and attacker.get("type") in ("HERO", "MINION")):
                hitters[option["source"]] = stat(attacker, "ATK", "attack")
    face_damage = sum(hitters.values())
    extra = sum(value for key, value in hitters.items() if swings(entities[key]) == 2
                and not stat(entities[key], "NUM_ATTACKS_THIS_TURN", ""))
    if face:
        state["战局评估"].update({"敌方英雄有效生命": life(face),
                                "当前可打脸各攻一次合计": face_damage,
                                "风怒可能追加伤害": extra})
    if face and 0 < life(face) <= face_damage + extra + 5:
        state["战局评估"]["检查斩杀"] = True
    state["抽牌推演"] = draw_checks(state)
    for option in board.options:
        source = entities.get(option["source"])
        if not source or source.get("CONTROLLER") != side:
            continue
        for target in option["targets"] if option["targeted"] else [None]:
            if target is not None and target not in entities:
                continue
            action = label(source)
            branch = option.get("branch")
            if branch is not None:
                count = len(option["slots"])
                if count not in (2, 3, 4) or option["slots"] != list(range(count)):
                    continue
                effect = cards.get(option["card"], {})
                name = effect.get("name") or option["name"]
                action += f' → 第{branch+1}项 {name}'
                state.setdefault("分支选项", {})[source["实体"]] = count
                text = effect.get("text")
                if text:
                    state.setdefault("分支效果", {})[name] = text
            if target:
                action += " → " + label(entities[target])
            score = 0
            if source.get("ZONE") == "HAND" and source.get("type") == "MINION":
                score = 4 + min(10, stat(source, "COST", "cost"))
            if (source.get("card") == "DREAM_05" and source.get("ZONE") == "HAND"
                    and target in hitters and 0 < life(face) <= hitters[target] + 5):
                score = 95
                action += f"；再用该随从攻击敌方英雄（预计{hitters[target]+5}点）"
            if branch is None and target and source.get("ZONE") == "PLAY" and source.get("type") in ("HERO", "MINION"):
                victim = entities[target]
                attack = stat(source, "ATK", "attack")
                if victim.get("CONTROLLER") != side:
                    if victim.get("type") == "HERO":
                        score = 100 if 0 < life(victim) <= attack and victim.get("IMMUNE") != "1" else 3
                        if score < 100 and source["实体"] in hitters and 0 < life(victim) <= face_damage:
                            score = 85 + min(attack, 9)
                    elif victim.get("type") == "MINION" and attack >= life(victim) and victim.get("DIVINE_SHIELD") != "1":
                        score = 8 + stat(victim, "ATK", "attack") + (10 if danger else 0)
            if refs is not None:
                pair = (option["source"], target)
                refs[action] = pair if branch is None else pair + (branch,)
            actions.append((score, action))
    actions.sort(key=lambda item: -item[0])
    if board.sequence and board.end_turn and state["玩家"][side].get("CURRENT_PLAYER") == "1" and state["对局"].get("STEP") == "MAIN_ACTION":
        actions.append((0, END_TURN))
    return state, [action for _, action in actions]
