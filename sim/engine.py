#!/usr/bin/env python3
"""
Headless Space City 7-AI Solo-vs-All Extraction Simulator (航天基地 7 AI 单三斗蛐蛐引擎)
Calibrated raid pacing (0s - 1500s / 25 raid minutes) so MandelBrick (120s), Boss Desmoulins,
Signal Jammer Sabotage, 1-Slot Drop-Bag Extract (540s), Dual-Switch Helicopter, and Ascension
Mission (920s) organically unfold in a single match.
"""
import argparse
import heapq
import json
import math
import os
import random
import sys

SIM_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SIM_DIR)
sys.path.insert(0, SIM_DIR)
from llm_brain import decide_utility


def pip(x, y, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-9) + xi):
            inside = not inside
        j = i
    return inside


class SpaceCityNavGrid:
    def __init__(self, data, step=16):
        self.step = step
        self.w = data["size"]["w"]
        self.h = data["size"]["h"]
        self.gw = self.w // step + 1
        self.gh = self.h // step + 1
        border = data["border"]
        buildings = data["buildings"]
        waters = data["waters"]
        self.grid = [[False] * self.gw for _ in range(self.gh)]
        for gy in range(self.gh):
            py = gy * step
            for gx in range(self.gw):
                px = gx * step
                if not pip(px, py, border):
                    continue
                if any(pip(px, py, b) for b in buildings):
                    continue
                if any(pip(px, py, w) for w in waters):
                    continue
                self.grid[gy][gx] = True

    def los(self, x1, y1, x2, y2, smokes):
        dist = math.hypot(x2 - x1, y2 - y1)
        if dist < 8:
            return True
        for sm in smokes:
            dx, dy = x2 - x1, y2 - y1
            t = max(0.0, min(1.0, ((sm["x"] - x1) * dx + (sm["y"] - y1) * dy) / (dist * dist)))
            cx, cy = x1 + t * dx, y1 + t * dy
            if math.hypot(cx - sm["x"], cy - sm["y"]) < sm["r"]:
                return False
        steps = max(2, int(dist // 16))
        for i in range(1, steps):
            u = i / steps
            px, py = x1 + (x2 - x1) * u, y1 + (y2 - y1) * u
            gx, gy = int(round(px / self.step)), int(round(py / self.step))
            if 0 <= gx < self.gw and 0 <= gy < self.gh and not self.grid[gy][gx]:
                return False
        return True

    def astar(self, sx, sy, tx, ty):
        sgx = max(0, min(self.gw - 1, int(round(sx / self.step))))
        sgy = max(0, min(self.gh - 1, int(round(sy / self.step))))
        tgx = max(0, min(self.gw - 1, int(round(tx / self.step))))
        tgy = max(0, min(self.gh - 1, int(round(ty / self.step))))
        if (sgx, sgy) == (tgx, tgy):
            return [(tx, ty)]
        pq = [(0.0, sgx, sgy)]
        g_cost = {(sgx, sgy): 0.0}
        parent = {}
        dirs = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                (-1, -1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (1, 1, 1.414)]
        best_node = (sgx, sgy)
        best_h = math.hypot(tgx - sgx, tgy - sgy)
        iters = 0
        while pq and iters < 2600:
            iters += 1
            _, cx, cy = heapq.heappop(pq)
            if (cx, cy) == (tgx, tgy):
                best_node = (cx, cy)
                break
            for dx, dy, c in dirs:
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < self.gw and 0 <= ny < self.gh and self.grid[ny][nx]:
                    ng = g_cost[(cx, cy)] + c
                    if ng < g_cost.get((nx, ny), 1e9):
                        g_cost[(nx, ny)] = ng
                        parent[(nx, ny)] = (cx, cy)
                        h = math.hypot(tgx - nx, tgy - ny)
                        if h < best_h:
                            best_h = h
                            best_node = (nx, ny)
                        heapq.heappush(pq, (ng + h * 1.15, nx, ny))
        path = []
        cur = best_node
        while cur in parent:
            path.append((cur[0] * self.step, cur[1] * self.step))
            cur = parent[cur]
        path.reverse()
        return path[::2] + [(best_node[0] * self.step, best_node[1] * self.step)]


def run_match(seed=42, max_time=1560.0, dt=2.0):
    rng = random.Random(seed)
    data_path = os.path.join(ROOT_DIR, "data", "space_city_map_data.json")
    data = json.load(open(data_path, encoding="utf-8"))
    nav = SpaceCityNavGrid(data)
    landmarks = data["landmarks"]
    px_per_m = data["px_per_meter"]

    spawn_keys = [k for k in landmarks if k.startswith("spawn_")]
    rng.shuffle(spawn_keys)

    agents = []
    for idx, cfg in enumerate(data["ai_roster"]):
        sp = landmarks[spawn_keys[idx]]
        ag = dict(cfg)
        ag.update({
            "x": float(sp["x"]),
            "y": float(sp["y"]),
            "yaw": 0.0,
            "hp": 100.0,
            "armor_dur": 115.0,
            "alive": True,
            "extracted": False,
            "extract_way": "",
            "kills": 0,
            "safebox_items": [],
            "rig_items": [],
            "bag_items": [],
            "safebox_cells_used": 0,
            "safebox_val": 0,
            "rig_val": 0,
            "bag_val": 0,
            "path": [],
            "action": "init",
            "target_landmark": spawn_keys[idx],
            "near_poi": sp["label"],
            "monologue": f"落地{sp['label']}，单三绝密航天开局！",
            "next_think_t": 2.0 + idx * 3.0,
            "heal_cd": 0.0,
            "skill_cd": 0.0,
            "combat_cd": 0.0,
        })
        agents.append(ag)

    mandel_sp = rng.choice(["mandel_spawn_1", "mandel_spawn_2"])
    world = {
        "time": 0.0,
        "data": data,
        "landmarks": landmarks,
        "jammer_active": True,
        "smokes": [],
        "yellow_strikes": [],
        "mandel": {
            "state": "locked",
            "landmark_id": mandel_sp,
            "x": landmarks[mandel_sp]["x"],
            "y": landmarks[mandel_sp]["y"],
            "carrier_id": None,
            "decoder_id": None,
            "station_id": None,
            "steal_count": 0,
            "decode_req": 240.0,
            "decode_prog": 0.0,
            "public_xy": None,
            "winner_id": None,
        },
        "boss": {
            "alive": True,
            "x": float(landmarks["poi_garden"]["x"]),
            "y": float(landmarks["poi_garden"]["y"]),
            "hp": 400.0,
            "tanks": [
                {"id": "tank_a", "hp": 220.0, "alive": True, "x": landmarks["poi_garden"]["x"] - 22.0, "y": landmarks["poi_garden"]["y"] + 16.0},
                {"id": "tank_b", "hp": 220.0, "alive": True, "x": landmarks["poi_garden"]["x"] + 22.0, "y": landmarks["poi_garden"]["y"] - 16.0},
            ],
            "strike_cd": 16.0,
        },
        "extracts": {
            "dropbag_open": False,
            "dropbag_slots": 1,
            "sw_centrifuge": False,
            "sw_blue": False,
            "heli_timer": 0.0,
        },
        "ascension": {
            "state": "locked",
            "owner_id": None,
            "timer": 0.0,
            "pve_guards": 0,
        },
        "events": [],
        "frames": [],
    }

    def log_ev(kind, text, focus_id=None, importance=50):
        world["events"].append({
            "t": round(world["time"], 1),
            "kind": kind,
            "text": text,
            "focus": focus_id,
            "score": importance,
        })

    def award_loot(ag, core_bonus=False, force_item=None):
        pool = data["loot_catalog"] if core_bonus else [i for i in data["loot_catalog"] if not i["core_only"]]
        item = dict(force_item if force_item else rng.choice(pool))
        cells = item["w"] * item["h"]
        if ag["safebox_cells_used"] + cells <= 9 and item["value"] >= 200000:
            ag["safebox_items"].append(item["name"])
            ag["safebox_cells_used"] += cells
            ag["safebox_val"] += item["value"]
        elif cells <= 4 and len(ag["rig_items"]) < 5:
            ag["rig_items"].append(item["name"])
            ag["rig_val"] += item["value"]
        else:
            ag["bag_items"].append(item["name"])
            ag["bag_val"] += item["value"]
        if item["grade"] == 6 and item["value"] >= 1000000:
            log_ev("red_loot", f"{ag['llm_name']}({ag['operator']}) 摸出大红【{item['name']}】(+{item['value']:,} 哈夫币)！", ag["id"], 88)

    t = 0.0
    while t <= max_time:
        world["time"] = t
        active_agents = [a for a in agents if a["alive"] and not a["extracted"]]
        if not active_agents:
            break

        if t >= 120.0 and world["mandel"]["state"] == "locked":
            world["mandel"]["state"] = "spawned"
            log_ev("mandel", f"曼德尔砖已在【{landmarks[mandel_sp]['label']}】解锁拾取！", None, 75)
        if t >= 540.0 and not world["extracts"]["dropbag_open"]:
            world["extracts"]["dropbag_open"] = True
            log_ev("extract", "东南侧【水平试车间】绝密唯一丢包撤离名额已开放！", None, 72)
        if t >= 920.0 and world["ascension"]["state"] == "locked":
            world["ascension"]["state"] = "available"
            log_ev("ascension", "发射区大桥【飞升者行动】已开放接取！", None, 85)

        world["smokes"] = [s for s in world["smokes"] if s["end_t"] > t]
        for ys in list(world["yellow_strikes"]):
            if t >= ys["hit_t"]:
                for ag in active_agents:
                    if math.hypot(ag["x"] - ys["x"], ag["y"] - ys["y"]) < 38:
                        ag["hp"] -= 36.0
                        log_ev("boss", f"德穆兰遥控战车黄烟导弹炸伤 {ag['llm_name']}({ag['operator']})！", ag["id"], 89)
                world["yellow_strikes"].remove(ys)

        if world["extracts"]["heli_timer"] > 0:
            world["extracts"]["heli_timer"] = max(0.0, world["extracts"]["heli_timer"] - dt)
            if world["extracts"]["heli_timer"] == 0.0:
                hx, hy = landmarks["extract_heli"]["x"], landmarks["extract_heli"]["y"]
                for ag in active_agents:
                    if math.hypot(ag["x"] - hx, ag["y"] - hy) < 95:
                        ag["extracted"] = True
                        ag["extract_way"] = "喷泉双闸直升机撤离"
                        log_ev("extract_ok", f"{ag['llm_name']}({ag['operator']}) 乘双闸直升机成功带出 {ag['safebox_val']+ag['rig_val']+ag['bag_val']:,} 哈夫币！", ag["id"], 94)
                world["extracts"]["sw_centrifuge"] = False
                world["extracts"]["sw_blue"] = False

        mb = world["mandel"]
        if mb["state"] == "carried":
            carrier = next((a for a in active_agents if a["id"] == mb["carrier_id"]), None)
            if carrier:
                mb["x"], mb["y"] = carrier["x"], carrier["y"]
                mb["public_xy"] = [round(carrier["x"], 1), round(carrier["y"], 1)]
            else:
                mb["state"] = "dropped"
                mb["carrier_id"] = None
        elif mb["state"] == "decoding":
            mb["decode_prog"] += dt
            if mb["decode_prog"] >= mb["decode_req"]:
                mb["state"] = "completed"
                mb["winner_id"] = mb["decoder_id"]
                winner = next((a for a in agents if a["id"] == mb["decoder_id"]), None)
                if winner:
                    winner["safebox_val"] += 2500000
                    log_ev("mandel_win", f"{winner['llm_name']}({winner['operator']}) 成功守住并破译【曼德尔砖】！保底入库！", winner["id"], 98)

        asc = world["ascension"]
        if asc["state"] == "taken_bait":
            asc["timer"] -= dt
            if asc["timer"] <= 0:
                asc["state"] = "launch_countdown"
                asc["timer"] = 60.0
        elif asc["state"] == "defending":
            asc["timer"] -= dt
            if asc["timer"] <= 0:
                asc["state"] = "cabin_loot"
                asc["timer"] = 16.0
                log_ev("ascension", "飞升270秒驻守完成！火箭舱落地开启15秒黄金大红搜刮期！", asc["owner_id"], 95)
        elif asc["state"] == "cabin_loot":
            asc["timer"] -= dt
            rx, ry = landmarks["extract_rocket"]["x"], landmarks["extract_rocket"]["y"]
            for ag in active_agents:
                if math.hypot(ag["x"] - rx, ag["y"] - ry) < 80 and not asc.get("cabin_looted"):
                    asc["cabin_looted"] = True
                    award_loot(ag, core_bonus=True, force_item=data["loot_catalog"][0])
            if asc["timer"] <= 0:
                asc["state"] = "launch_countdown"
                asc["timer"] = 60.0
                log_ev("ascension", "火箭点火倒计时最后 60 秒！全图幸存干员冲刺飞升台！", asc["owner_id"], 96)
        elif asc["state"] == "launch_countdown":
            asc["timer"] -= dt
            if asc["timer"] <= 0:
                rx, ry = landmarks["extract_rocket"]["x"], landmarks["extract_rocket"]["y"]
                for ag in active_agents:
                    if math.hypot(ag["x"] - rx, ag["y"] - ry) < 110:
                        ag["extracted"] = True
                        ag["extract_way"] = "飞升者火箭撤离"
                        log_ev("extract_ok", f"{ag['llm_name']}({ag['operator']}) 搭乘飞升火箭极限撤离！总收益 {ag['safebox_val']+ag['rig_val']+ag['bag_val']:,} 哈夫币！", ag["id"], 100)
                asc["state"] = "finished"

        for ag in active_agents:
            ag["skill_cd"] = max(0.0, ag["skill_cd"] - dt)
            ag["heal_cd"] = max(0.0, ag["heal_cd"] - dt)
            ag["combat_cd"] = max(0.0, ag["combat_cd"] - dt)
            if ag["hp"] < 72 and ag["heal_cd"] <= 0:
                ag["hp"] = min(100.0, ag["hp"] + 45.0)
                ag["heal_cd"] = 14.0

            if t >= ag["next_think_t"] or not ag["path"]:
                dec = decide_utility(ag, world, rng)
                ag["action"] = dec["action"]
                ag["target_landmark"] = dec["target_landmark"]
                ag["monologue"] = dec["monologue"]
                tgt = landmarks.get(ag["target_landmark"], landmarks["poi_ceo"])
                ag["near_poi"] = tgt["label"]
                ag["path"] = nav.astar(ag["x"], ag["y"], tgt["x"], tgt["y"])
                ag["next_think_t"] = t + rng.uniform(18.0, 34.0)

            if ag["path"]:
                wx, wy = ag["path"][0]
                dx, dy = wx - ag["x"], wy - ag["y"]
                d = math.hypot(dx, dy)
                speed = 7.5 * dt  # calibrated to Space City 30-min raid scale
                if d <= speed:
                    ag["x"], ag["y"] = float(wx), float(wy)
                    ag["path"].pop(0)
                else:
                    ag["x"] += dx / d * speed
                    ag["y"] += dy / d * speed
                    ag["yaw"] = math.atan2(dy, dx)

            tgt = landmarks.get(ag["target_landmark"])
            if tgt and math.hypot(ag["x"] - tgt["x"], ag["y"] - tgt["y"]) < 42:
                act = ag["action"]
                if act == "loot_poi" and rng.random() < 0.30:
                    is_core = ag["target_landmark"] in ("poi_ceo", "poi_centrifuge", "poi_blue", "poi_buoyancy", "poi_black")
                    award_loot(ag, core_bonus=is_core)
                elif act == "sabotage_jammer" and world["jammer_active"]:
                    world["jammer_active"] = False
                    ag["rig_val"] += 120000
                    log_ev("jammer_off", f"{ag['llm_name']}({ag['operator']}) 摧毁了核心区哈夫克信号屏蔽器！全员小地图恢复，获赏金 120,000！", ag["id"], 89)
                elif act == "grab_mandel" and mb["state"] in ("spawned", "dropped"):
                    mb["state"] = "carried"
                    mb["carrier_id"] = ag["id"]
                    log_ev("mandel_pick", f"{ag['llm_name']}({ag['operator']}) 拾取了【曼德尔砖】！红菱标记全图暴露！", ag["id"], 93)
                elif act == "deliver_mandel" and mb["carrier_id"] == ag["id"]:
                    mb["state"] = "decoding"
                    mb["carrier_id"] = None
                    mb["decoder_id"] = ag["id"]
                    mb["station_id"] = ag["target_landmark"]
                    mb["x"], mb["y"] = tgt["x"], tgt["y"]
                    log_ev("mandel_decode", f"{ag['llm_name']}({ag['operator']}) 在【{tgt['label']}】启动曼德尔砖破译（需守 {int(mb['decode_req'])} 秒）！", ag["id"], 91)
                elif act == "steal_mandel" and mb["state"] == "decoding" and mb["decoder_id"] != ag["id"]:
                    holder = next((a for a in active_agents if a["id"] == mb["decoder_id"]), None)
                    if not holder or math.hypot(holder["x"] - tgt["x"], holder["y"] - tgt["y"]) > 75:
                        mb["steal_count"] += 1
                        mb["decode_req"] = max(90.0, 240.0 - 30.0 * mb["steal_count"])
                        mb["decode_prog"] = min(mb["decode_prog"], mb["decode_req"] - 30.0)
                        mb["decoder_id"] = ag["id"]
                        log_ev("mandel_steal", f"{ag['llm_name']}({ag['operator']}) 偷家截胡曼德尔砖！破译总时长缩减30秒至 {int(mb['decode_req'])} 秒！", ag["id"], 96)
                elif act == "pull_switch_c" and not world["extracts"]["sw_centrifuge"]:
                    world["extracts"]["sw_centrifuge"] = True
                    log_ev("switch", f"{ag['llm_name']}({ag['operator']}) 拉下了【离心室一楼电闸】！", ag["id"], 78)
                    if world["extracts"]["sw_blue"]:
                        world["extracts"]["heli_timer"] = 300.0
                        log_ev("switch", "双闸合闸！喷泉桥下直升机撤离点开启 5 分钟倒计时！", ag["id"], 88)
                elif act == "pull_switch_b" and not world["extracts"]["sw_blue"]:
                    world["extracts"]["sw_blue"] = True
                    log_ev("switch", f"{ag['llm_name']}({ag['operator']}) 拉下了【蓝室一楼电闸】！", ag["id"], 78)
                    if world["extracts"]["sw_centrifuge"]:
                        world["extracts"]["heli_timer"] = 300.0
                        log_ev("switch", "双闸合闸！喷泉桥下直升机撤离点开启 5 分钟倒计时！", ag["id"], 88)
                elif act == "rush_dropbag" and world["extracts"]["dropbag_open"] and world["extracts"]["dropbag_slots"] > 0:
                    world["extracts"]["dropbag_slots"] = 0
                    dropped = ag["bag_val"]
                    ag["bag_val"] = 0
                    ag["bag_items"] = []
                    ag["extracted"] = True
                    ag["extract_way"] = "试车间唯一丢包撤离"
                    log_ev("extract_ok", f"{ag['llm_name']}({ag['operator']}) 抢走绝密唯一丢包撤名额（弃包损失 {dropped:,}，保住 {ag['safebox_val']+ag['rig_val']:,} 哈夫币）！", ag["id"], 95)
                    continue
                elif act in ("fake_ascension_camp", "start_ascension") and asc["state"] == "available":
                    asc["owner_id"] = ag["id"]
                    if act == "fake_ascension_camp":
                        asc["state"] = "taken_bait"
                        asc["timer"] = 240.0
                        ag["target_landmark"] = "bridge_camp"
                        ag["path"] = nav.astar(ag["x"], ag["y"], landmarks["bridge_camp"]["x"], landmarks["bridge_camp"]["y"])
                        log_ev("ascension_bait", f"全图警报！{ag['llm_name']}({ag['operator']}) 接了飞升却不开电脑，转身爬上大桥集装箱堵桥钓鱼！", ag["id"], 97)
                    else:
                        asc["state"] = "defending"
                        asc["timer"] = 270.0
                        asc["pve_guards"] = 6
                        ag["target_landmark"] = "ascension_terminal"
                        log_ev("ascension_def", f"全图震动！{ag['llm_name']}({ag['operator']}) 破译飞升终端开启270秒驻守，哈夫克机枪兵/喷火兵与武装直升机进场！", ag["id"], 97)

            # Boss Desmoulins + 2 Bullet-Immune Tanks
            boss = world["boss"]
            if boss["alive"]:
                bd = math.hypot(ag["x"] - boss["x"], ag["y"] - boss["y"])
                if bd < 115 and nav.los(ag["x"], ag["y"], boss["x"], boss["y"], world["smokes"]):
                    boss["strike_cd"] -= dt
                    if boss["strike_cd"] <= 0 and any(tk["alive"] for tk in boss["tanks"]):
                        boss["strike_cd"] = 24.0
                        world["yellow_strikes"].append({"x": ag["x"], "y": ag["y"], "hit_t": t + 10.0})
                    if rng.random() < 0.14:
                        ag["hp"] -= 28.0
                        if not ag["explosive_skill"]:
                            # Disengage from bullet-immune tanks!
                            esc = landmarks["poi_buoyancy"]
                            ag["path"] = nav.astar(ag["x"], ag["y"], esc["x"], esc["y"])
                    alive_tanks = [tk for tk in boss["tanks"] if tk["alive"]]
                    if alive_tanks:
                        if ag["explosive_skill"] and ag["skill_cd"] <= 0:
                            ag["skill_cd"] = 14.0
                            alive_tanks[0]["hp"] -= 130.0
                            if alive_tanks[0]["hp"] <= 0:
                                alive_tanks[0]["alive"] = False
                                log_ev("boss_tank", f"{ag['llm_name']}({ag['operator']}) 用爆炸技能炸毁德穆兰无敌遥控战车！", ag["id"], 88)
                    else:
                        boss["hp"] -= 65.0
                        if boss["hp"] <= 0:
                            boss["alive"] = False
                            for drop in data["boss_desmoulins"]["drops"]:
                                award_loot(ag, core_bonus=True, force_item=drop)
                            ag["armor_tier"] = 5
                            ag["armor_dur"] = 125.0
                            log_ev("boss_kill", f"{ag['llm_name']}({ag['operator']}) 击杀安全总监【德穆兰】，舔走五级甲、满改M700与总裁红卡！", ag["id"], 99)

            # Tactical PvP Skirmishes (with cover/smoke disengage so gunfights span the raid)
            if ag["combat_cd"] <= 0:
                for other in active_agents:
                    if other["id"] == ag["id"] or not other["alive"]:
                        continue
                    dist_px = math.hypot(other["x"] - ag["x"], other["y"] - ag["y"])
                    dist_m = dist_px / px_per_m
                    if dist_m <= 56.0 and nav.los(ag["x"], ag["y"], other["x"], other["y"], world["smokes"]):
                        ag["yaw"] = math.atan2(other["y"] - ag["y"], other["x"] - ag["x"])
                        ag["combat_cd"] = 6.0
                        band_m = str(min(80, int(round(dist_m / 10.0) * 10)))
                        ttk_ms = ag["weapon"]["ttk_ms"].get(band_m, 450.0)
                        armor_mult = 1.15 if other["armor_tier"] >= 6 else (1.0 if other["armor_tier"] == 5 else 0.86)
                        burst_dmg = (420.0 / max(180.0, ttk_ms)) * 22.0 / armor_mult * rng.uniform(0.75, 1.25)
                        other["armor_dur"] = max(0.0, other["armor_dur"] - burst_dmg * 0.65)
                        other["hp"] -= burst_dmg * (0.72 if other["armor_dur"] > 0 else 1.12)
                        if other["hp"] < 48 and other["hp"] > 0:
                            if other["smoke_skill"] and other["skill_cd"] <= 0:
                                other["skill_cd"] = 25.0
                                world["smokes"].append({"x": other["x"], "y": other["y"], "r": 50.0, "end_t": t + 14.0})
                        if other["hp"] <= 0:
                            other["alive"] = False
                            other["hp"] = 0.0
                            ag["kills"] += 1
                            looted_val = other["rig_val"] + other["bag_val"] + int(other["weapon"]["build_price"] * 0.65)
                            ag["bag_val"] += looted_val
                            other["rig_val"] = 0
                            other["bag_val"] = 0
                            if mb["carrier_id"] == other["id"]:
                                mb["carrier_id"] = ag["id"]
                            log_ev("pvp_kill", f"{ag['llm_name']}({ag['operator']}) 用 {ag['weapon']['name']} 淘汰 {other['llm_name']}({other['operator']})，舔包暴赚 +{looted_val:,} 哈夫币！", ag["id"], 97)
                        break

        world["frames"].append({
            "t": round(t, 1),
            "jam": world["jammer_active"],
            "mandel": {"st": mb["state"], "x": round(mb["x"], 1), "y": round(mb["y"], 1), "prog": round(mb["decode_prog"], 1), "req": mb["decode_req"]},
            "asc": {"st": asc["state"], "tm": round(asc["timer"], 1)},
            "boss": {"alive": boss["alive"], "hp": round(boss["hp"], 1), "tanks": sum(1 for tk in boss["tanks"] if tk["alive"])},
            "agents": [
                {
                    "id": a["id"],
                    "x": round(a["x"], 1),
                    "y": round(a["y"], 1),
                    "yaw": round(a["yaw"], 2),
                    "hp": round(a["hp"], 1),
                    "alive": a["alive"],
                    "ext": a["extracted"],
                    "val": a["safebox_val"] + a["rig_val"] + a["bag_val"],
                    "act": a["action"],
                }
                for a in agents
            ]
        })
        t += dt

    hi_events = [ev for ev in world["events"] if ev["score"] >= 85]
    shots = []
    last_end = -20.0
    for ev in hi_events:
        st = max(0.0, ev["t"] - 6.0)
        if st < last_end + 2.0:
            continue
        en = min(world["time"], ev["t"] + 8.0)
        last_end = en
        focus = ev["focus"] or agents[0]["id"]
        mode = "1p" if ev["kind"] in ("pvp_kill", "boss_kill") else ("free_spline" if "ascension" in ev["kind"] else "3p_follow")
        shots.append({
            "id": f"shot_{len(shots)+1:02d}",
            "label": ev["text"][:30],
            "sim_time": [round(st, 1), round(en, 1)],
            "mode": mode,
            "target": focus,
            "fov": 75 if mode == "1p" else 55,
            "zone": "launch_bridge" if "ascension" in ev["kind"] else "core_five_rooms",
        })
        if len(shots) >= 14:
            break

    edl = {"project": "DeltaSim_SpaceCity_7AI", "fps": 60, "total_shots": len(shots), "shots": shots}
    replay = {
        "meta": {"map": "航天基地 (Space City)", "seed": seed, "duration_s": round(world["time"], 1)},
        "roster": [{k: a[k] for k in ("id", "llm_name", "operator", "color", "weapon_name", "kills", "alive", "extracted", "extract_way", "safebox_val", "rig_val", "bag_val")} for a in agents],
        "events": world["events"],
        "frames": world["frames"],
    }
    return replay, edl


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    replay, edl = run_match(seed=args.seed)
    rep_path = os.path.join(ROOT_DIR, "replays", "sample_replay.json")
    edl_path = os.path.join(ROOT_DIR, "replays", "sample_director_edl.json")
    json.dump(replay, open(rep_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(edl, open(edl_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"Match complete ({replay['meta']['duration_s']}s): {len(replay['events'])} events, {edl['total_shots']} EDL highlight shots.")
    for r in sorted(replay["roster"], key=lambda x: x["safebox_val"] + x["rig_val"] + x["bag_val"], reverse=True):
        tot = r["safebox_val"] + r["rig_val"] + r["bag_val"]
        st = r["extract_way"] if r["extracted"] else ("存活" if r["alive"] else "阵亡(仅保底安全箱)")
        kept = tot if r["extracted"] else r["safebox_val"]
        print(f"  {r['llm_name']:12s} ({r['operator']}) | Kills={r['kills']} | {st:18s} | 结算带出={kept:,} 哈夫币")
