"""Verify resolved actions before advancing a same-turn plan."""
import re


def stat(card, key):
    return int(card.get(key, card.get(key.lower(), 0) if key != "ATK" else card.get("attack", 0)) or 0)


def life(card):
    return stat(card, "HEALTH") - stat(card, "DAMAGE") + stat(card, "ARMOR")


CHECK_VERSION = "20261216.2"


def decision_checks(state, outlook):
    """Use only observable quantities. No assumed enemy hand or guaranteed damage."""
    if state.get("起手换牌") or state.get("我方待选") or "凝视目标" in state:
        return {}
    info = state.get("战局评估", {})
    hp = info.get("我方英雄有效生命", 0)
    pressure = info.get("敌方现有随从和武器潜在攻击（未扣嘲讽）", 0)
    face = info.get("当前可打脸各攻一次合计", 0)
    enemy = info.get("敌方英雄有效生命", 0)
    checks = {}
    draw = state.get("抽牌推演", {})
    for owner in ("我方","对方"):
        data = draw.get(owner, {})
        natural = data.get("若直接自然抽一张", {})
        if data.get("风险情景") or natural.get("爆牌") or natural.get("疲劳伤害"):
            checks[owner+"爆牌与疲劳"] = {"自然抽爆牌":natural.get("爆牌",0),
                "自然抽疲劳":natural.get("疲劳伤害",0),"风险情景":list(data.get("风险情景",{}))}
    next_hit = draw.get("我方",{}).get("若直接自然抽一张",{}).get("疲劳伤害",0)
    if next_hit and 0 < hp <= pressure + next_hit:
        checks["撑到下次自然抽牌后"] = {"未扣阻挡时至少需抵消":pressure+next_hit-hp+1,
                                "核对":"已含当前场攻和自然抽疲劳，勿重复相加；有额外抽牌或洗牌则重新计算。"}
    if 0 < hp <= pressure:
        checks["生存"] = {"未扣阻挡时至少需抵消": pressure - hp + 1,
                        "核对":"逐个扣除确实被挡或被解的攻击者，计入复生、亡语、反伤和回复，比较余血。"}
    if 0 < face < enemy:
        rows = outlook.get("单次攻击推演（按候选序号）", {}).get("结果", {})
        if any(row[0] > 0 for row in rows.values()) and any(row[0] == 0 for row in rows.values()):
            checks["抢血或交换"] = {"各攻一次全打脸后敌方账面余血": enemy-face,
                              "核对":"比较必要交换后还差多少伤害，若最大威胁被解，下轮还能否收尾。"}
    if pressure and any(c.get("ZONE") == "PLAY" and c.get("CONTROLLER") != state.get("我方玩家编号")
                        and c.get("type") == "MINION" and not stat(c, "SILENCED")
                        and any(stat(c,tag) or (tag not in c and word in (c.get("text") or ""))
                                for tag,word in (("REBORN","复生"),("DEATHRATTLE","亡语")))
                        for c in state.get("场面及我方手牌", [])):
        checks["触发后场面"] = "牌文或状态提示复生或亡语，先确认是否仍生效，再算结算后的剩余攻击者与补刀费用。"
    return checks


def attack_outlook(state, choices):
    """Compare one legal attack at a time, without guessing hidden cards."""
    side = state.get("我方玩家编号")
    cards = {c["实体"]: c for c in state["场面及我方手牌"] if c.get("ZONE") == "PLAY"}

    def power(c):
        if c.get("type") != "MINION" or any(c.get(k) == "1" for k in ("FROZEN","DORMANT","CANT_ATTACK")):
            return 0
        return stat(c, "ATK") * (2 if c.get("WINDFURY") == "1" else 1)

    def damage(src, dst):
        if dst.get("IMMUNE") == "1" or dst.get("DIVINE_SHIELD") == "1":
            return 0
        return stat(src, "ATK")

    def killed(dst, src, amount):
        return amount > 0 and (amount >= life(dst) or src.get("POISONOUS") == "1")

    own = {k: power(c) for k,c in cards.items() if c.get("CONTROLLER") == side}
    enemy = sum(power(c) for k,c in cards.items() if k not in own)
    rows = {}
    for index, (src, dst) in choices.items():
        a, b = cards.get(src, {}), cards.get(dst, {})
        if (src not in own or dst in own or a.get("type") not in ("MINION", "HERO")
                or b.get("type") not in ("MINION", "HERO")):
            continue
        # Defending heroes do not retaliate. Attacking heroes do deal damage.
        hit = damage(a, b)
        counter = 0 if b["type"] == "HERO" else damage(b, a)
        remaining = [v for k,v in own.items() if k != src or not killed(a,b,counter)]
        pressure = enemy - (power(b) if killed(b,a,hit) else 0)
        total = sum(remaining)
        rows[index] = [hit if b["type"] == "HERO" else 0, counter if a["type"] == "HERO" else 0,
                       pressure, total, total - max(remaining, default=0)]
    if not rows:
        return {}
    return {"单次攻击推演（按候选序号）": {
        "列": ["本次打脸","英雄反伤","敌下轮随从攻","我下轮留场攻","若我方最高输出被解后余攻"],
        "假设": "只算本次基础互伤与风怒，双方随从其余不变。未计武器后续、嘲讽阻挡、吸血、复生、亡语、其他触发及状态变化。场攻不等于可打脸伤害。",
        "结果": rows}}


def stable(a, b, allowed=()):
    return all(a.get(k) == b.get(k) for k in a.keys() | b.keys()
               if k != "ZONE_POSITION" and k not in allowed)


def hit(before, after, damage, attacker=False, poison=False):
    if before.get("IMMUNE") == "1":
        damage = 0
    shield = damage > 0 and before.get("DIVINE_SHIELD") == "1"
    if shield:
        damage = 0
    if life(before) <= damage or (damage and poison):
        return after is None and before.get("type") == "MINION"
    if after is None or life(before) - life(after) != damage:
        return False
    allowed = {"DAMAGE","ARMOR"}
    if shield:
        if after.get("DIVINE_SHIELD") == "1":
            return False
        allowed.add("DIVINE_SHIELD")
    if attacker:
        allowed.update(("EXHAUSTED","NUM_ATTACKS_THIS_TURN","STEALTH"))
    return stable(before, after, allowed)


def predictable(old, new, src, dst):
    card, target = old.get(src, {}), old.get(dst, {})
    if not card:
        return False
    added = new.keys() - old.keys()
    touched = {src}
    side = card.get("CONTROLLER")
    def on_board(kind, friendly=True):
        return next((k for k,c in old.items() if c.get("ZONE") == "PLAY" and
                     c.get("type") == kind and (c.get("CONTROLLER") == side) == friendly), None)
    if (card.get("ZONE") == "PLAY" and card.get("type") in ("MINION","HERO")
            and target.get("type") in ("MINION","HERO")
            and target.get("CONTROLLER") != card.get("CONTROLLER")):
        touched.add(dst)
        counter = stat(target,"ATK") if target["type"] == "MINION" else 0
        after = new.get(src)
        weapon = on_board("WEAPON") if card["type"] == "HERO" else None
        if weapon:
            w = old[weapon]
            remaining = int(w.get("DURABILITY", w.get("HEALTH", w.get("health",0)))) - stat(w,"DAMAGE")
            if remaining == 1 and weapon not in new and after:
                if stat(after,"ATK") != max(0,stat(card,"ATK") - stat(w,"ATK")):
                    return False
                after = dict(after)
                if "ATK" in card:
                    after["ATK"] = card["ATK"]
                else:
                    after.pop("ATK",None)
            elif (remaining <= 1 or weapon not in new or not stable(w,new[weapon],{"DAMAGE"})
                  or stat(new[weapon],"DAMAGE") != stat(w,"DAMAGE")+1):
                return False
            touched.add(weapon)
        if (not hit(card,after,counter,True,target.get("POISONOUS") == "1")
                or not hit(target,new.get(dst),stat(card,"ATK"),False,card.get("POISONOUS") == "1")):
            return False
    elif card.get("card") == "CORE_TRL_111" and card.get("ZONE") == "HAND":
        hero = on_board("HERO")
        if (on_board("WEAPON") or hero not in new or new.get(src,{}).get("ZONE") != "PLAY"
                or not stable(card,new[src],{"ZONE","COST"})
                or not stable(old[hero],new[hero],{"ATK"})
                or stat(new[hero],"ATK") != stat(old[hero],"ATK")+stat(card,"ATK")):
            return False
        touched.add(hero)
    elif card.get("type") == "HERO_POWER" and card.get("name") == "稳固射击" and not dst:
        face = on_board("HERO",False)
        if (not face or src not in new or not stable(card,new[src],{"EXHAUSTED"})
                or not hit(old[face],new.get(face),2)):
            return False
        touched.add(face)
    elif card.get("type") == "HERO_POWER" and card.get("name") == "变形" and not dst:
        hero = next((k for k,c in old.items() if c.get("type") == "HERO" and
                     c.get("CONTROLLER") == card.get("CONTROLLER") and c.get("ZONE") == "PLAY"),None)
        if (hero not in new or src not in new or not stable(card,new[src],{"EXHAUSTED"})
                or not stable(old[hero],new[hero],{"ATK","ARMOR"})
                or any(stat(new[hero],k)-stat(old[hero],k) != 1 for k in ("ATK","ARMOR"))):
            return False
        touched.add(hero)
        if len(added) == 1 and new[next(iter(added))].get("card") == "CS2_017o":
            added = set()
    else:
        text = re.sub(r"<[^>]*>", "", card.get("text") or "")
        others = sum(k != src and c.get("ZONE") == "HAND" and c.get("CONTROLLER") == side
                     for k,c in old.items())
        # The raptor grants a random bonus to a subsequent minion, not itself.
        known = card.get("ZONE") == "HAND" and (
            (card.get("card") == "CORE_BRM_013" and others >= 1)
            or (card.get("card") == "TIME_601" and others >= 3)
            or card.get("card") == "EDR_849")
        if not known and re.search(r"随机|发现|抽.{0,6}牌|回溯|置入手牌|选择一|抉择|洗入",text):
            return False
        if card.get("ZONE") == "HAND" and card.get("type") == "MINION":
            if (new.get(src,{}).get("ZONE") != "PLAY"
                    or not stable(card,new[src],{"ZONE","EXHAUSTED","COST"})):
                return False
        elif card.get("ZONE") == "HAND" and card.get("type") == "SPELL":
            if src in new:
                return False
        elif card.get("type") in ("LOCATION","HERO_POWER") and card.get("ZONE") == "PLAY":
            if src not in new or not stable(card,new[src],{"EXHAUSTED","DURABILITY","DAMAGE"}):
                return False
        else:
            return False
        if dst and dst in old:
            if card.get("card") == "CORE_UNG_205" and card.get("ZONE") == "HAND":
                if new.get(dst,{}).get("FROZEN") != "1" or not stable(target,new[dst],{"FROZEN"}):
                    return False
                touched.add(dst)
            damage = re.search(r"造成[^0-9]{0,3}(\d+)点伤害",text)
            if damage:
                if not hit(target,new.get(dst),int(damage[1])):
                    return False
                touched.add(dst)
                if card.get("card") == "EDR_262" and dst not in new:
                    if len(added) != 1:
                        return False
                    wolf = new[next(iter(added))]
                    if (wolf.get("card") != "EDR_850pe" or wolf.get("ZONE") != "PLAY"
                            or wolf.get("CONTROLLER") != card.get("CONTROLLER")
                            or stat(wolf,"ATK") != 3 or life(wolf) != 2 or wolf.get("RUSH") != "1"):
                        return False
                    added = set()
        if card.get("name") == "纳拉雷克斯，龙群先锋":
            for k,c in old.items():
                if c.get("ZONE") == "HAND" and k != src and k in new and c.get("COST") != new[k].get("COST"):
                    if not stable(c,new[k],{"COST"}) or new[k].get("COST") != "1":
                        return False
                    touched.add(k)
    return not added and all(k in new and stable(old[k],new[k]) for k in old.keys()-touched)
