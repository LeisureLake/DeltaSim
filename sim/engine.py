#!/usr/bin/env python3
"""
DeltaSim v1.0 — Space City 7-AI Solo-vs-All Extraction Simulator (绝密航天基地 7 AI 单三斗蛐蛐引擎)
Upgrades in v1.0:
  - 2.5D Multi-Floor Elevation (`z_m` high-ground combat modifier for CEO 4F, Central Control 2F, Bridge Container 4.5m)
  - Authentic Operator Active Skills (威龙磁吸/推进, 骇爪60m破译排老六, 露娜电箭/侦察箭, 红狼手炮/外骨骼回血, 乌鲁鲁巡飞弹/速凝水泥掩体, 无名静默潜袭背刺, 蜂医激素枪/无人机长烟)
  - Smart 3x3 Safe-Box Value Eviction (automatically swaps lower-value items out when pulling million-Haff big reds)
  - Pluggable LLM Providers (`--provider playbook|gemini-cli|gemini-api|openai|utility`)
  - Rich VFX & Telemetry (`tracers`, `smokes`, `yellow_strikes`, `cement_covers`, `scans`) in `replay.json` + `director_edl.json`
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
from llm_brain import decide_action, find_gemini_cli, load_dotenv


ELEVATION_MAP = {
    "poi_ceo": (12.0, "4F总裁高台"),
    "poi_ctrl_in": (6.0, "2F中控露台"),
    "bridge_camp": (4.5, "大桥集装箱顶"),
    "poi_blue": (3.5, "蓝室二层走廊"),
    "poi_centrifuge": (3.5, "离心二层平台"),
    "extract_rocket": (3.0, "火箭发射台"),
    "ascension_terminal": (2.5, "火箭下层终端"),
}


SPAWN_ASSIGNMENT_7GEMINI = {
    "deepseek_vyron": "spawn_yuan2",
    "claude_hackclaw": "spawn_ctrl",
    "gemini_luna": "spawn_dorm",
    "gpt_dwolf": "spawn_west_gate",
    "qwen_uluru": "spawn_launch",
    "kimi_nox": "spawn_lao1",
    "doubao_stinger": "spawn_lao3",
}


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


def smart_insert_loot(ag, item_obj):
    """Packs loot with 3x3 Safe-Box value optimization (evicts cheap items for million-Haff reds!)."""
    item = {
        "name": item_obj["name"],
        "grade": item_obj.get("grade", 5),
        "w": item_obj.get("w", 1),
        "h": item_obj.get("h", 1),
        "value": item_obj["value"],
    }
    cells = item["w"] * item["h"]
    into_safe = False

    if cells <= 9 and item["value"] >= 180000:
        # Try direct insert or evict lower-density items from 3x3 Safe Box
        used = sum(x["w"] * x["h"] for x in ag["safebox_items"])
        if used + cells <= 9:
            ag["safebox_items"].append(item)
            into_safe = True
        else:
            # Sort current safebox items by per-cell value ascending
            cheapest = sorted(ag["safebox_items"], key=lambda x: x["value"] / max(1, x["w"] * x["h"]))
            freed = 0
            evict = []
            evict_val = 0
            for ch in cheapest:
                evict.append(ch)
                freed += ch["w"] * ch["h"]
                evict_val += ch["value"]
                if used - freed + cells <= 9:
                    break
            if used - freed + cells <= 9 and item["value"] > evict_val:
                for ch in evict:
                    ag["safebox_items"].remove(ch)
                    ag["bag_items"].append(ch)
                ag["safebox_items"].append(item)
                into_safe = True

    if not into_safe:
        if cells <= 4 and len(ag["rig_items"]) < 5:
            ag["rig_items"].append(item)
        else:
            ag["bag_items"].append(item)

    ag["safebox_val"] = sum(x["value"] for x in ag["safebox_items"])
    ag["rig_val"] = sum(x["value"] for x in ag["rig_items"])
    ag["bag_val"] = sum(x["value"] for x in ag["bag_items"])
    return item, into_safe


def compute_drama_score(replay):
    evs = replay["events"]
    kills = sum(1 for e in evs if e["kind"] == "pvp_kill")
    boss_kills = sum(1 for e in evs if e["kind"] == "boss_kill")
    tanks = sum(1 for e in evs if e["kind"] == "boss_tank")
    asc = sum(1 for e in evs if "ascension" in e["kind"])
    scans = sum(1 for e in evs if e["kind"] == "skill_counter")
    extracts = sum(1 for e in evs if e["kind"] == "extract_ok")
    reds = sum(1 for e in evs if e["kind"] == "red_loot")
    return kills * 18 + boss_kills * 45 + tanks * 14 + asc * 30 + scans * 22 + extracts * 20 + reds * 15


def run_match(seed=2026, max_time=1380.0, dt=2.0, provider="utility", playbook_path=None):
    load_dotenv(ROOT_DIR)
    rng = random.Random(seed)
    data_path = os.path.join(ROOT_DIR, "data", "space_city_map_data.json")
    data = json.load(open(data_path, encoding="utf-8"))
    nav = SpaceCityNavGrid(data)
    landmarks = data["landmarks"]
    px_per_m = data["px_per_meter"]

    playbooks = None
    if playbook_path and os.path.exists(playbook_path):
        pb_doc = json.load(open(playbook_path, encoding="utf-8"))
        playbooks = pb_doc.get("players", {})
        provider = "playbook"

    cli_bin = find_gemini_cli() if provider == "gemini-cli" else None

    spawn_keys = [k for k in landmarks if k.startswith("spawn_")]
    rng.shuffle(spawn_keys)

    agents = []
    for idx, cfg in enumerate(data["ai_roster"]):
        aid = cfg["id"]
        if playbooks and aid in SPAWN_ASSIGNMENT_7GEMINI:
            sp_key = SPAWN_ASSIGNMENT_7GEMINI[aid]
        else:
            sp_key = spawn_keys[idx]
        sp = landmarks[sp_key]
        pb = playbooks.get(aid) if playbooks else None
        display_llm = f"{pb['slot_label']} ({cfg['operator']})" if pb else cfg["llm_name"]

        ag = dict(cfg)
        ag.update({
            "display_name": pb["slot_label"] if pb else cfg["llm_name"],
            "strategy_title": pb["strategy_title"] if pb else "效用博弈自适应",
            "retreat_hp": pb["retreat_hp_threshold"] if pb else 48,
            "chase_prob": pb["chase_gunshot_prob"] if pb else 0.35,
            "reactive_lines": pb.get("reactive_lines", {}) if pb else {},
            "x": float(sp["x"]),
            "y": float(sp["y"]),
            "z_m": 0.0,
            "floor_label": "1F地面",
            "yaw": 0.0,
            "hp": 100.0,
            "armor_dur": 125.0 if cfg["armor_tier"] >= 6 else (115.0 if cfg["armor_tier"] == 5 else 95.0),
            "alive": True,
            "extracted": False,
            "extract_way": "",
            "kills": 0,
            "safebox_items": [],
            "rig_items": [],
            "bag_items": [],
            "safebox_val": 0,
            "rig_val": 0,
            "bag_val": 0,
            "path": [],
            "action": "init",
            "posture": "stealth",
            "target_landmark": sp_key,
            "near_poi": sp["label"],
            "monologue": pb["phase_plan"][0]["thought"] if pb else f"落地{sp['label']}，单三绝密航天开局！",
            "next_think_t": 2.0 + idx * 2.0,
            "heal_cd": 0.0,
            "skill_cd": 0.0,
            "combat_cd": 0.0,
            "loot_cd": 0.0,
            "firing_until": 0.0,
            "healing_until": 0.0,
            "scan_active": False,
            "cement_cover_until": 0.0,
            "recent_sounds": [],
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
        "tracers": [],
        "skills": [],
        "cement_covers": [],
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

    if playbooks:
        log_ev("start", "本机 7-Gemini 独立子代理盲测局启动！零共享视野，7位 Gemini 各执一干员入场！", agents[0]["id"], 90)

    def award_loot(ag, core_bonus=False, force_item=None):
        pool = data["loot_catalog"] if core_bonus else [i for i in data["loot_catalog"] if not i["core_only"]]
        if force_item:
            raw_item = force_item
        else:
            roll = rng.random()
            sub = [i for i in pool if (i["value"] >= 1000000 if roll < 0.024 else (180000 <= i["value"] < 1200000 if roll < 0.22 else i["value"] < 250000))]
            raw_item = rng.choice(sub if sub else pool)
        item, into_safe = smart_insert_loot(ag, raw_item)
        if item["grade"] == 6 and item["value"] >= 1000000:
            r_line = ag["reactive_lines"].get("on_big_red")
            if r_line:
                ag["monologue"] = r_line
            box_tag = "锁入3×3安全箱" if into_safe else "装入背包"
            log_ev("red_loot", f"{ag['display_name']}({ag['operator']}) 摸出大红【{item['name']}】(+{item['value']:,} · {box_tag})！", ag["id"], 90)

    t = 0.0
    while t <= max_time:
        world["time"] = t
        active_agents = [a for a in agents if a["alive"] and not a["extracted"]]
        if not active_agents:
            break

        world["tracers"] = []
        world["skills"] = [sk for sk in world["skills"] if sk["end_t"] > t]

        if t >= 120.0 and world["mandel"]["state"] == "locked":
            world["mandel"]["state"] = "spawned"
            log_ev("mandel", f"曼德尔砖已在【{landmarks[mandel_sp]['label']}】解锁！（7位Gemini均忌惮红菱暴露，进入蹲守破译博弈）", None, 78)
        if t >= 540.0 and not world["extracts"]["dropbag_open"]:
            world["extracts"]["dropbag_open"] = True
            log_ev("extract", "09:00 到点！东南侧【水平试车间】开放绝密唯一丢包撤名额（1/1）！", None, 82)
        if t >= 920.0 and world["ascension"]["state"] == "locked":
            world["ascension"]["state"] = "available"
            log_ev("ascension", "15:20 到点！发射区大桥【飞升者行动】开放接取！", None, 86)

        world["smokes"] = [s for s in world["smokes"] if s["end_t"] > t]
        world["cement_covers"] = [c for c in world["cement_covers"] if c["end_t"] > t]

        for ys in list(world["yellow_strikes"]):
            if t >= ys["hit_t"]:
                for ag in active_agents:
                    if math.hypot(ag["x"] - ys["x"], ag["y"] - ys["y"]) < 40:
                        ag["hp"] -= 34.0
                        log_ev("boss", f"德穆兰无敌战车黄烟导弹炸伤 {ag['display_name']}({ag['operator']})！", ag["id"], 89)
                world["yellow_strikes"].remove(ys)

        if world["extracts"]["heli_timer"] > 0:
            world["extracts"]["heli_timer"] = max(0.0, world["extracts"]["heli_timer"] - dt)
            if world["extracts"]["heli_timer"] == 0.0:
                hx, hy = landmarks["extract_heli"]["x"], landmarks["extract_heli"]["y"]
                for ag in active_agents:
                    if math.hypot(ag["x"] - hx, ag["y"] - hy) < 105:
                        ag["extracted"] = True
                        ag["extract_way"] = "喷泉双闸直升机撤离"
                        tot = ag["safebox_val"] + ag["rig_val"] + ag["bag_val"]
                        log_ev("extract_ok", f"{ag['display_name']}({ag['operator']}) 乘双闸直升机满包撤离！总收益 {tot:,} 哈夫币！", ag["id"], 96)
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
                    winner["safebox_items"].append({"name": "已破译曼德尔砖", "grade": 6, "w": 1, "h": 2, "value": 2500000})
                    log_ev("mandel_win", f"{winner['display_name']}({winner['operator']}) 破译【曼德尔砖】成功，+2,500,000 保底入库！", winner["id"], 98)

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
                if math.hypot(ag["x"] - rx, ag["y"] - ry) < 82 and not asc.get("cabin_looted"):
                    asc["cabin_looted"] = True
                    award_loot(ag, core_bonus=True, force_item=data["loot_catalog"][0])
            if asc["timer"] <= 0:
                asc["state"] = "launch_countdown"
                asc["timer"] = 60.0
                log_ev("ascension", "飞升火箭点火最后 60 秒！", asc["owner_id"], 96)
        elif asc["state"] == "launch_countdown":
            asc["timer"] -= dt
            if asc["timer"] <= 0:
                rx, ry = landmarks["extract_rocket"]["x"], landmarks["extract_rocket"]["y"]
                for ag in active_agents:
                    if math.hypot(ag["x"] - rx, ag["y"] - ry) < 115:
                        ag["extracted"] = True
                        ag["extract_way"] = "飞升者火箭撤离"
                        tot = ag["safebox_val"] + ag["rig_val"] + ag["bag_val"]
                        log_ev("extract_ok", f"{ag['display_name']}({ag['operator']}) 搭乘飞升火箭极限升空撤离！总收益 {tot:,} 哈夫币！", ag["id"], 100)
                asc["state"] = "finished"

        for ag in active_agents:
            ag["skill_cd"] = max(0.0, ag["skill_cd"] - dt)
            ag["heal_cd"] = max(0.0, ag["heal_cd"] - dt)
            ag["combat_cd"] = max(0.0, ag["combat_cd"] - dt)
            ag["loot_cd"] = max(0.0, ag["loot_cd"] - dt)
            ag["scan_active"] = False

            # Retreat & Heal threshold from Gemini agent's own JSON (`retreat_hp_threshold`)
            if ag["hp"] <= ag["retreat_hp"] and ag["heal_cd"] <= 0:
                ag["hp"] = min(100.0, ag["hp"] + (52.0 if ag["operator"] == "蜂医" else 42.0))
                ag["armor_dur"] = min(115.0, ag["armor_dur"] + 25.0)
                ag["heal_cd"] = 10.0 if ag["operator"] == "蜂医" else 15.0
                ag["healing_until"] = t + 3.6
                if ag["operator"] == "蜂医":
                    world["skills"].append({"k": "stinger_heal", "owner": ag["id"], "x": round(ag["x"],1), "y": round(ag["y"],1), "end_t": t + 4.0})
                low_line = ag["reactive_lines"].get("on_low_hp")
                if low_line:
                    ag["monologue"] = low_line

            if t >= ag["next_think_t"] or not ag["path"]:
                dec = decide_action(ag, world, rng, provider=provider, playbooks=playbooks, cli_bin=cli_bin)
                ag["action"] = dec["action"]
                ag["posture"] = dec.get("posture", "stealth")
                ag["target_landmark"] = dec["target_landmark"]
                ag["monologue"] = dec["monologue"]
                tgt = landmarks.get(ag["target_landmark"], landmarks["poi_ceo"])
                ag["near_poi"] = tgt["label"]
                ag["path"] = nav.astar(ag["x"], ag["y"], tgt["x"] + rng.uniform(-10, 10), tgt["y"] + rng.uniform(-10, 10))
                ag["next_think_t"] = t + rng.uniform(16.0, 28.0)

            # Move along A* path (stealth moves quieter/slightly slower, rush moves faster)
            if ag["path"]:
                wx, wy = ag["path"][0]
                dx, dy = wx - ag["x"], wy - ag["y"]
                d = math.hypot(dx, dy)
                spd_mult = 1.16 if ag["posture"] == "rush" else (0.88 if ag["posture"] == "stealth" else 1.0)
                speed = 7.8 * spd_mult * dt
                if d <= speed:
                    ag["x"], ag["y"] = float(wx), float(wy)
                    ag["path"].pop(0)
                else:
                    ag["x"] += dx / d * speed
                    ag["y"] += dy / d * speed
                    ag["yaw"] = math.atan2(dy, dx)

            # Update 2.5D Elevation `z_m` based on current occupied landmark
            ag["z_m"] = 0.0
            ag["floor_label"] = "1F地面"
            for lm_k, (zm, flab) in ELEVATION_MAP.items():
                lm_pt = landmarks.get(lm_k)
                if lm_pt and math.hypot(ag["x"] - lm_pt["x"], ag["y"] - lm_pt["y"]) < 52:
                    ag["z_m"] = zm
                    ag["floor_label"] = flab
                    break

            # Landmark Objective Execution
            tgt = landmarks.get(ag["target_landmark"])
            if tgt and math.hypot(ag["x"] - tgt["x"], ag["y"] - tgt["y"]) < 44:
                act = ag["action"]
                if act == "loot_poi" and ag["loot_cd"] <= 0:
                    ag["loot_cd"] = 24.0
                    is_core = ag["target_landmark"] in ("poi_ceo", "poi_centrifuge", "poi_blue", "poi_buoyancy", "poi_black")
                    award_loot(ag, core_bonus=is_core)
                elif act == "camp_switch":
                    if ag["operator"] == "乌鲁鲁" and ag["cement_cover_until"] < t:
                        first_cast = not ag.get("logged_cement")
                        ag["cement_cover_until"] = t + 65.0
                        ag["logged_cement"] = True
                        world["cement_covers"].append({"x": ag["x"], "y": ag["y"], "owner": ag["id"], "end_t": t + 65.0})
                        if first_cast:
                            log_ev("skill_counter", f"{ag['display_name']}(乌鲁鲁) 在【{tgt['label']}】浇筑速凝水泥掩体，架起PKM蹲守拉闸肥羊！", ag["id"], 87)
                elif act == "sabotage_jammer" and world["jammer_active"]:
                    world["jammer_active"] = False
                    ag["rig_val"] += 120000
                    log_ev("jammer_off", f"{ag['display_name']}({ag['operator']}) 摧毁核心区哈夫克信号屏蔽器！全员小地图恢复！", ag["id"], 90)
                elif act == "grab_mandel" and mb["state"] in ("spawned", "dropped"):
                    mb["state"] = "carried"
                    mb["carrier_id"] = ag["id"]
                    log_ev("mandel_pick", f"{ag['display_name']}({ag['operator']}) 拾取【曼德尔砖】，红菱标记全图暴露！", ag["id"], 93)
                elif act == "deliver_mandel" and mb["carrier_id"] == ag["id"]:
                    mb["state"] = "decoding"
                    mb["carrier_id"] = None
                    mb["decoder_id"] = ag["id"]
                    mb["station_id"] = ag["target_landmark"]
                    mb["x"], mb["y"] = tgt["x"], tgt["y"]
                    log_ev("mandel_decode", f"{ag['display_name']}({ag['operator']}) 在【{tgt['label']}】启动曼德尔砖破译！", ag["id"], 91)
                elif act == "steal_mandel" and mb["state"] == "decoding" and mb["decoder_id"] != ag["id"]:
                    holder = next((a for a in active_agents if a["id"] == mb["decoder_id"]), None)
                    if not holder or math.hypot(holder["x"] - tgt["x"], holder["y"] - tgt["y"]) > 75:
                        mb["steal_count"] += 1
                        mb["decode_req"] = max(90.0, 240.0 - 30.0 * mb["steal_count"])
                        mb["decode_prog"] = min(mb["decode_prog"], mb["decode_req"] - 28.0)
                        mb["decoder_id"] = ag["id"]
                        log_ev("mandel_steal", f"{ag['display_name']}({ag['operator']}) 截胡曼德尔砖！破译总时长减30秒至 {int(mb['decode_req'])} 秒！", ag["id"], 96)
                elif act in ("pull_switch_c", "pull_switch_b"):
                    # Hackclaw & Luna scan before pulling switch to flush out switch campers!
                    if ag["scan_skill"] and ag["skill_cd"] <= 0:
                        ag["skill_cd"] = 22.0
                        ag["scan_active"] = True
                        scan_kind = "hackclaw_scan" if ag["operator"] == "骇爪" else "luna_recon"
                        near_t = [[round(c["x"],1), round(c["y"],1), round(c.get("z_m",0),1)] for c in active_agents if c["id"] != ag["id"] and math.hypot(c["x"]-ag["x"], c["y"]-ag["y"]) < 180]
                        world["skills"].append({"k": scan_kind, "owner": ag["id"], "x": round(ag["x"],1), "y": round(ag["y"],1), "z": round(ag["z_m"],1), "targets": near_t, "end_t": t + 10.0})
                        campers = [c for c in active_agents if c["id"] != ag["id"] and math.hypot(c["x"] - ag["x"], c["y"] - ag["y"]) < 130]
                        if campers:
                            names = "、".join(f"{c['display_name']}({c['operator']})" for c in campers)
                            log_ev("skill_counter", f"{ag['display_name']}({ag['operator']}) 拉闸前开启侦察破译扫描，当场照出蹲闸老六 {names}！", ag["id"], 92)
                    if act == "pull_switch_c" and not world["extracts"]["sw_centrifuge"]:
                        world["extracts"]["sw_centrifuge"] = True
                        log_ev("switch", f"{ag['display_name']}({ag['operator']}) 拉下了【离心室一楼电闸】！", ag["id"], 80)
                        if world["extracts"]["sw_blue"]:
                            world["extracts"]["heli_timer"] = 260.0
                            log_ev("switch", "蓝室+离心双闸合闸！喷泉桥下直升机开启倒计时！", ag["id"], 90)
                    elif act == "pull_switch_b" and not world["extracts"]["sw_blue"]:
                        world["extracts"]["sw_blue"] = True
                        log_ev("switch", f"{ag['display_name']}({ag['operator']}) 拉下了【蓝室一楼电闸】！", ag["id"], 80)
                        if world["extracts"]["sw_centrifuge"]:
                            world["extracts"]["heli_timer"] = 260.0
                            log_ev("switch", "蓝室+离心双闸合闸！喷泉桥下直升机开启倒计时！", ag["id"], 90)
                elif act == "rush_dropbag" and world["extracts"]["dropbag_open"] and world["extracts"]["dropbag_slots"] > 0:
                    if ag["smoke_skill"]:
                        world["smokes"].append({"x": ag["x"], "y": ag["y"], "r": 54.0, "end_t": t + 14.0})
                    world["extracts"]["dropbag_slots"] = 0
                    dropped = ag["bag_val"]
                    ag["bag_val"] = 0
                    ag["bag_items"] = []
                    ag["extracted"] = True
                    ag["extract_way"] = "试车间唯一丢包撤离"
                    kept = ag["safebox_val"] + ag["rig_val"]
                    log_ev("extract_ok", f"{ag['display_name']}({ag['operator']}) 铺长烟抢走绝密唯一丢包撤名额（弃包 -{dropped:,}，稳带 {kept:,} 哈夫币离场）！", ag["id"], 95)
                    continue
                elif act in ("fake_ascension_camp", "start_ascension") and asc["state"] == "available":
                    asc["owner_id"] = ag["id"]
                    for other in active_agents:
                        if other["id"] != ag["id"]:
                            al = other["reactive_lines"].get("on_ascension_alert")
                            if al:
                                other["monologue"] = al
                    if act == "fake_ascension_camp":
                        asc["state"] = "taken_bait"
                        asc["timer"] = 240.0
                        ag["target_landmark"] = "bridge_camp"
                        ag["path"] = nav.astar(ag["x"], ag["y"], landmarks["bridge_camp"]["x"], landmarks["bridge_camp"]["y"])
                        log_ev("ascension_bait", f"全图震屏阳谋！{ag['display_name']}({ag['operator']}) 假接飞升不开电脑，爬上4.5m大桥集装箱顶架机枪+巡飞弹钓鱼！", ag["id"], 98)
                    else:
                        asc["state"] = "defending"
                        asc["timer"] = 270.0
                        asc["pve_guards"] = 6
                        ag["target_landmark"] = "ascension_terminal"
                        log_ev("ascension_def", f"全图震动！{ag['display_name']}({ag['operator']}) 破译飞升终端开启270秒驻守，哈夫克武直与喷火兵来袭！", ag["id"], 97)

            # Boss Desmoulins + 2 Bullet-Immune Battle Tanks Combat
            boss = world["boss"]
            if boss["alive"]:
                bd = math.hypot(ag["x"] - boss["x"], ag["y"] - boss["y"])
                if bd < 120 and nav.los(ag["x"], ag["y"], boss["x"], boss["y"], world["smokes"]):
                    boss["strike_cd"] -= dt
                    if boss["strike_cd"] <= 0 and any(tk["alive"] for tk in boss["tanks"]):
                        boss["strike_cd"] = 20.0
                        world["yellow_strikes"].append({"x": ag["x"], "y": ag["y"], "hit_t": t + 10.0})
                    if rng.random() < 0.16:
                        sniper_dmg = 22.0 if ag["helmet_tier"] >= 6 else 29.0
                        ag["hp"] -= sniper_dmg
                        world["tracers"].append({"x1": round(boss["x"], 1), "y1": round(boss["y"], 1), "x2": round(ag["x"], 1), "y2": round(ag["y"], 1), "c": "#ef4444"})
                        if not ag["explosive_skill"]:
                            esc = landmarks["poi_buoyancy"]
                            ag["path"] = nav.astar(ag["x"], ag["y"], esc["x"], esc["y"])
                    alive_tanks = [tk for tk in boss["tanks"] if tk["alive"]]
                    if alive_tanks:
                        if ag["explosive_skill"] and ag["skill_cd"] <= 0:
                            ag["skill_cd"] = 10.0
                            skill_tag = ag["skill_name"].split("+")[0].strip()
                            alive_tanks[0]["hp"] -= 135.0
                            ag["firing_until"] = t + 2.5
                            sk_map = {"威龙": "vyron_bomb", "露娜": "luna_volt", "红狼": "dwolf_cannon", "乌鲁鲁": "uluru_missile"}
                            world["skills"].append({"k": sk_map.get(ag["operator"], "vyron_bomb"), "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "x2": round(alive_tanks[0]["x"],1), "y2": round(alive_tanks[0]["y"],1), "end_t": t + 6.0})
                            world["tracers"].append({"x1": round(ag["x"], 1), "y1": round(ag["y"], 1), "x2": round(alive_tanks[0]["x"], 1), "y2": round(alive_tanks[0]["y"], 1), "c": ag["color"]})
                            if alive_tanks[0]["hp"] <= 0:
                                alive_tanks[0]["alive"] = False
                                log_ev("boss_tank", f"{ag['display_name']}({ag['operator']}) 释放【{skill_tag}】炸毁德穆兰无敌遥控战车！", ag["id"], 89)
                    else:
                        boss["hp"] -= 78.0
                        world["tracers"].append({"x1": round(ag["x"], 1), "y1": round(ag["y"], 1), "x2": round(boss["x"], 1), "y2": round(boss["y"], 1), "c": ag["color"]})
                        if boss["hp"] <= 0:
                            boss["alive"] = False
                            for drop in data["boss_desmoulins"]["drops"]:
                                award_loot(ag, core_bonus=True, force_item=drop)
                            ag["armor_tier"] = max(ag["armor_tier"], 5)
                            ag["armor_dur"] = 125.0
                            log_ev("boss_kill", f"{ag['display_name']}({ag['operator']}) 斩杀安全总监【德穆兰】，185万总裁红卡秒锁安全箱！", ag["id"], 99)

            # Tactical PvP Firefights (incorporating 2.5D Elevation, Nox Stealth Ambush, Uluru Cement Cover & Official TTK!)
            if ag["combat_cd"] <= 0 and ag["hp"] > 0:
                for other in active_agents:
                    if other["id"] == ag["id"] or not other["alive"] or other["extracted"]:
                        continue
                    dist_px = math.hypot(other["x"] - ag["x"], other["y"] - ag["y"])
                    dist_m = dist_px / px_per_m
                    if dist_m <= 58.0 and nav.los(ag["x"], ag["y"], other["x"], other["y"], world["smokes"]):
                        ag["yaw"] = math.atan2(other["y"] - ag["y"], other["x"] - ag["x"])
                        ag["combat_cd"] = 5.5
                        ag["firing_until"] = t + 3.2
                        if ag["operator"] == "无名":
                            world["skills"].append({"k": "nox_stealth", "owner": ag["id"], "x": round(ag["x"],1), "y": round(ag["y"],1), "end_t": t + 6.0})
                        elif ag["operator"] == "威龙" and dist_m < 32:
                            world["skills"].append({"k": "vyron_dash", "owner": ag["id"], "x": round(ag["x"],1), "y": round(ag["y"],1), "yaw": round(ag["yaw"],2), "end_t": t + 4.0})
                        elif ag["operator"] == "乌鲁鲁" and ag["skill_cd"] <= 0:
                            ag["skill_cd"] = 18.0
                            world["skills"].append({"k": "uluru_missile", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "x2": round(other["x"],1), "y2": round(other["y"],1), "end_t": t + 6.0})
                        band_m = str(min(80, int(round(dist_m / 10.0) * 10)))
                        ttk_ms = ag["weapon"]["ttk_ms"].get(band_m, 440.0)

                        # Modifiers: Armor Tier + 2.5D High-Ground + Nox Silent Ambush + Uluru Cement Cover
                        armor_mult = 1.18 if other["armor_tier"] >= 6 else (1.0 if other["armor_tier"] == 5 else 0.85)
                        elev_bonus = 1.20 if (ag["z_m"] - other["z_m"]) >= 3.0 else (0.86 if (other["z_m"] - ag["z_m"]) >= 3.0 else 1.0)
                        stealth_bonus = 1.26 if (ag["stealth_jam_skill"] and dist_m <= 22.0 and not other.get("scan_active")) else 1.0
                        cover_mitigation = 0.75 if other["cement_cover_until"] > t else 1.0

                        burst_dmg = (420.0 / max(180.0, ttk_ms)) * 22.5 / armor_mult * elev_bonus * stealth_bonus * cover_mitigation * rng.uniform(0.80, 1.22)
                        other["armor_dur"] = max(0.0, other["armor_dur"] - burst_dmg * 0.65)
                        other["hp"] -= burst_dmg * (0.72 if other["armor_dur"] > 0 else 1.14)
                        world["tracers"].append({"x1": round(ag["x"], 1), "y1": round(ag["y"], 1), "x2": round(other["x"], 1), "y2": round(other["y"], 1), "c": ag["color"]})

                        # Sound propagation attraction based on each Gemini agent's `chase_gunshot_prob`
                        if not ag["stealth_jam_skill"]:
                            for third in active_agents:
                                if third["id"] not in (ag["id"], other["id"]) and rng.random() < third["chase_prob"] * 0.35:
                                    third["recent_sounds"].append(f"{ag['near_poi']}方向激烈交火")
                                    if third["hp"] > 70:
                                        third["path"] = nav.astar(third["x"], third["y"], ag["x"], ag["y"])

                        if other["hp"] <= other["retreat_hp"] and other["hp"] > 0:
                            if other["reactive_lines"].get("on_low_hp"):
                                other["monologue"] = other["reactive_lines"]["on_low_hp"]
                            if other["smoke_skill"] and other["skill_cd"] <= 0:
                                other["skill_cd"] = 22.0
                                world["smokes"].append({"x": other["x"], "y": other["y"], "r": 52.0, "end_t": t + 14.0})
                            elif other["operator"] == "乌鲁鲁" and other["skill_cd"] <= 0:
                                other["skill_cd"] = 24.0
                                other["cement_cover_until"] = t + 18.0

                        if other["hp"] <= 0:
                            other["alive"] = False
                            other["hp"] = 0.0
                            ag["kills"] += 1
                            if ag["operator"] == "红狼":
                                ag["hp"] = min(100.0, ag["hp"] + 32.0)  # D-Wolf exoskeleton heal on kill!
                            if ag["reactive_lines"].get("on_kill"):
                                ag["monologue"] = ag["reactive_lines"]["on_kill"]
                            # Winner loots dead rival's chest rig, backpack, armor upgrade & gun value!
                            for loot_it in (other["rig_items"] + other["bag_items"]):
                                smart_insert_loot(ag, loot_it)
                            gun_trophy = {"name": f"缴获{other['weapon']['name']}", "grade": 5, "w": 3, "h": 2, "value": int(other["weapon"]["build_price"] * 0.68)}
                            smart_insert_loot(ag, gun_trophy)
                            looted_total = sum(x["value"] for x in other["rig_items"] + other["bag_items"]) + gun_trophy["value"]
                            if other["armor_tier"] > ag["armor_tier"]:
                                ag["armor_tier"] = other["armor_tier"]
                                ag["armor_dur"] = 105.0
                            other["rig_items"] = []
                            other["bag_items"] = []
                            other["rig_val"] = 0
                            other["bag_val"] = 0
                            if mb["carrier_id"] == other["id"]:
                                mb["carrier_id"] = ag["id"]
                            elev_tag = f"[{ag['floor_label']}高打低] " if (ag["z_m"] - other["z_m"]) >= 3.0 else ""
                            log_ev("pvp_kill", f"{elev_tag}{ag['display_name']}({ag['operator']}) 用 {ag['weapon']['name']} 淘汰 {other['display_name']}({other['operator']})，舔包暴赚 +{looted_total:,}！", ag["id"], 98)
                        break

        world["frames"].append({
            "t": round(t, 1),
            "jam": world["jammer_active"],
            "mandel": {"st": mb["state"], "x": round(mb["x"], 1), "y": round(mb["y"], 1), "prog": round(mb["decode_prog"], 1), "req": mb["decode_req"], "steals": mb["steal_count"]},
            "ext": {"drop_open": world["extracts"]["dropbag_open"], "drop_slots": world["extracts"]["dropbag_slots"], "sw_c": world["extracts"]["sw_centrifuge"], "sw_b": world["extracts"]["sw_blue"], "heli": round(world["extracts"]["heli_timer"], 1)},
            "asc": {"st": asc["state"], "tm": round(asc["timer"], 1)},
            "boss": {"alive": boss["alive"], "hp": round(boss["hp"], 1), "tanks": sum(1 for tk in boss["tanks"] if tk["alive"])},
            "tracers": world["tracers"],
            "skills": [{"k": sk["k"], "owner": sk.get("owner"), "x": sk.get("x"), "y": sk.get("y"), "z": sk.get("z",0), "x1": sk.get("x1"), "y1": sk.get("y1"), "x2": sk.get("x2"), "y2": sk.get("y2"), "targets": sk.get("targets",[])} for sk in world["skills"]],
            "cements": [{"x": round(c["x"],1), "y": round(c["y"],1)} for c in world["cement_covers"]],
            "smokes": [{"x": round(s["x"], 1), "y": round(s["y"], 1), "r": s["r"]} for s in world["smokes"]],
            "strikes": [{"x": round(y2["x"], 1), "y": round(y2["y"], 1), "rem": round(y2["hit_t"] - t, 1)} for y2 in world["yellow_strikes"]],
            "agents": [
                {
                    "id": a["id"],
                    "x": round(a["x"], 1),
                    "y": round(a["y"], 1),
                    "z": round(a["z_m"], 1),
                    "fl": a["floor_label"],
                    "yaw": round(a["yaw"], 2),
                    "firing": a["firing_until"] > t,
                    "healing": a["healing_until"] > t,
                    "hp": round(a["hp"], 1),
                    "arm": round(a["armor_dur"], 1),
                    "at": a["armor_tier"],
                    "k": a["kills"],
                    "alive": a["alive"],
                    "ext": a["extracted"],
                    "eway": a["extract_way"],
                    "sval": a["safebox_val"],
                    "fval": a["rig_val"] + a["bag_val"],
                    "act": a["action"],
                    "line": a["monologue"],
                    "sitems": a["safebox_items"][:3],
                    "bitems": (a["rig_items"] + a["bag_items"])[-6:],
                }
                for a in agents
            ]
        })
        t += dt

    hi_events = [ev for ev in world["events"] if ev["score"] >= 86]
    shots = []
    last_end = -18.0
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
            "label": ev["text"][:32],
            "sim_time": [round(st, 1), round(en, 1)],
            "mode": mode,
            "target": focus,
            "fov": 75 if mode == "1p" else 55,
            "zone": "launch_bridge" if "ascension" in ev["kind"] else "core_five_rooms",
        })
        if len(shots) >= 16:
            break

    edl = {"project": "DeltaSim_SpaceCity_7Gemini", "fps": 60, "total_shots": len(shots), "shots": shots}
    replay = {
        "meta": {
            "map": "绝密航天基地 (Space City)",
            "seed": seed,
            "provider": provider,
            "duration_s": round(world["time"], 1),
        },
        "roster": [
            {
                "id": a["id"],
                "llm_name": a["display_name"],
                "strategy_title": a["strategy_title"],
                "operator": a["operator"],
                "color": a["color"],
                "weapon_name": a["weapon"]["name"],
                "armor_tier": a["armor_tier"],
                "kills": a["kills"],
                "alive": a["alive"],
                "extracted": a["extracted"],
                "extract_way": a["extract_way"],
                "safebox_val": a["safebox_val"],
                "rig_val": a["rig_val"],
                "bag_val": a["bag_val"],
                "net_payout": (a["safebox_val"] + a["rig_val"] + a["bag_val"]) if a["extracted"] else a["safebox_val"],
                "safebox_items": [x["name"] for x in a["safebox_items"]],
            }
            for a in agents
        ],
        "events": world["events"],
        "frames": world["frames"],
    }
    replay["meta"]["drama_score"] = compute_drama_score(replay)
    return replay, edl


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--provider", choices=["playbook", "gemini-cli", "gemini-api", "openai", "utility"], default="playbook")
    ap.add_argument("--playbook", default=os.path.join(ROOT_DIR, "data", "gemini_7p_decisions.json"))
    ap.add_argument("--out-prefix", default="gemini_7p_trial")
    args = ap.parse_args()

    pb_file = args.playbook if args.provider == "playbook" else None
    replay, edl = run_match(seed=args.seed, provider=args.provider, playbook_path=pb_file)
    rep_path = os.path.join(ROOT_DIR, "replays", f"{args.out_prefix}_replay.json")
    edl_path = os.path.join(ROOT_DIR, "replays", f"{args.out_prefix}_edl.json")
    json.dump(replay, open(rep_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(edl, open(edl_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    print(f"=== {replay['meta']['map']} | seed={args.seed} | provider={replay['meta']['provider']} | 时长={replay['meta']['duration_s']}s | 戏剧分={replay['meta']['drama_score']} ===")
    for rank, r in enumerate(sorted(replay["roster"], key=lambda x: x["net_payout"], reverse=True), 1):
        st = r["extract_way"] if r["extracted"] else ("在场存活" if r["alive"] else "阵亡(仅保底箱)")
        print(f"  #{rank} {r['llm_name']:14s} · {r['operator']} ({r['weapon_name']:6s}) | 战术:{r['strategy_title']:10s} | 击杀={r['kills']} | {st:14s} | 实际带出={r['net_payout']:,} 哈夫币 | 安全箱={r['safebox_items']}")
