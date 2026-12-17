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


ELEVATION_ZONES = [
    # (landmark_key, peak_z_m, inner_flat_r_px, stair_outer_r_px, floor_label)
    ("poi_ceo", 12.0, 52.0, 82.0, "4F总裁连廊"),
    ("poi_ctrl_in", 6.0, 52.0, 82.0, "2F中控露台"),
    ("bridge_camp", 4.5, 52.0, 78.0, "2F大桥集装箱顶"),
    ("poi_blue", 4.5, 52.0, 78.0, "2F蓝室二楼"),
    ("poi_centrifuge", 4.5, 52.0, 78.0, "2F离心二楼"),
    ("extract_rocket", 3.0, 52.0, 78.0, "火箭发射台"),
    ("ascension_terminal", 2.5, 52.0, 74.0, "发射台下层终端"),
]

HAAVK_NPC_SPECS = [
    {"id": "hv_ctrl_2f",   "name": "哈夫克二楼狙击手", "role": "sniper",  "lm": "poi_ctrl_in",      "ox":  16.0, "oy":  10.0, "z": 6.0,  "fl": "2F中控露台", "hp": 110.0},
    {"id": "hv_ctrl_1f",   "name": "哈夫克中控卫兵",   "role": "trooper", "lm": "poi_ctrl_bridge",  "ox": -18.0, "oy": -22.0, "z": 0.0,  "fl": "1F中控大厅", "hp": 100.0},
    {"id": "hv_ceo_4f",    "name": "哈夫克总裁机枪兵", "role": "heavy",   "lm": "poi_ceo",          "ox":  14.0, "oy": -12.0, "z": 12.0, "fl": "4F总裁连廊", "hp": 165.0},
    {"id": "hv_garden_1f", "name": "哈夫克亲卫盾兵",   "role": "shield",  "lm": "poi_garden",       "ox": -18.0, "oy": -14.0, "z": 0.0,  "fl": "1F核心花园", "hp": 150.0},
    {"id": "hv_blue_1f",   "name": "哈夫克蓝室盾兵",   "role": "shield",  "lm": "switch_blue",      "ox":  -8.0, "oy":  12.0, "z": 0.0,  "fl": "1F蓝室闸口", "hp": 145.0},
    {"id": "hv_blue_2f",   "name": "哈夫克蓝室二楼兵", "role": "trooper", "lm": "poi_blue",         "ox":  12.0, "oy": -10.0, "z": 4.5,  "fl": "2F蓝室二楼", "hp": 105.0},
    {"id": "hv_cent_2f",   "name": "哈夫克离心机枪兵", "role": "heavy",   "lm": "poi_centrifuge",   "ox": -12.0, "oy":  10.0, "z": 4.5,  "fl": "2F离心二楼", "hp": 160.0},
    {"id": "hv_black_1f",  "name": "哈夫克黑室投弹兵", "role": "grenadier","lm": "poi_black",       "ox":  14.0, "oy":  14.0, "z": 0.0,  "fl": "1F黑室机房", "hp": 115.0},
    {"id": "hv_buoy_2f",   "name": "哈夫克浮力二楼狙", "role": "sniper",  "lm": "poi_buoyancy",     "ox": -14.0, "oy":  12.0, "z": 4.5,  "fl": "2F浮力栈道", "hp": 105.0},
    {"id": "hv_dorm_2f",   "name": "哈夫克宿舍哨兵",   "role": "trooper", "lm": "spawn_dorm",       "ox":  32.0, "oy":  28.0, "z": 4.5,  "fl": "2F宿舍阳台", "hp": 95.0},
    {"id": "hv_work_1f",   "name": "哈夫克试车间卫兵", "role": "trooper", "lm": "extract_dropbag",  "ox": -20.0, "oy": -18.0, "z": 0.0,  "fl": "1F试车间",   "hp": 105.0},
    {"id": "hv_bridge_2f", "name": "哈夫克大桥火箭兵", "role": "rpg",     "lm": "ascension_take",   "ox":  14.0, "oy":  36.0, "z": 1.5,  "fl": "跨海大桥面", "hp": 145.0},
]


COMBAT_ELEV_MAP = {
    "poi_ceo": 12.0, "poi_ctrl_in": 6.0, "bridge_camp": 4.5,
    "poi_blue": 3.5, "poi_centrifuge": 3.5, "extract_rocket": 3.0, "ascension_terminal": 2.5,
}

def compute_combat_elevation(px, py, landmarks):
    for lm_k, zm in COMBAT_ELEV_MAP.items():
        lm_pt = landmarks.get(lm_k)
        if lm_pt and math.hypot(px - lm_pt["x"], py - lm_pt["y"]) < 52:
            return zm
    return 0.0

def compute_smooth_elevation(px, py, landmarks):
    """Computes continuous 3D elevation `z_m` including smooth stair ramps between 1F, 2F (+4.5/+6m), Bridge (+1.4/+4.5m) & 4F (+12m)."""
    best_z = 0.0
    best_label = "1F地面"
    if 525.0 <= px <= 655.0 and 1105.0 <= py <= 1305.0:
        best_z = 1.4
        best_label = "跨海大桥桥面"
    for lm_k, peak_z, r_in, r_out, flab in ELEVATION_ZONES:
        lm_pt = landmarks.get(lm_k)
        if not lm_pt:
            continue
        d = math.hypot(px - lm_pt["x"], py - lm_pt["y"])
        if d <= r_in:
            if peak_z > best_z:
                best_z = peak_z
                best_label = flab
        elif d <= r_out:
            frac = 1.0 - (d - r_in) / max(1.0, (r_out - r_in))
            ramp_z = round(peak_z * frac, 2)
            if ramp_z > best_z:
                best_z = ramp_z
                best_label = f"楼梯->{flab}" if frac < 0.85 else flab
    return round(best_z, 2), best_label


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
    DIRS = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
            (-1, -1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (1, 1, 1.4142)]
    DIR_BIT = {(-1, 0): 1, (1, 0): 2, (0, -1): 4, (0, 1): 8,
               (-1, -1): 16, (1, -1): 32, (-1, 1): 64, (1, 1): 128}

    def __init__(self, data, step=5):
        import base64
        self.w = data["size"]["w"]
        self.h = data["size"]["h"]
        elev_path = os.path.join(ROOT_DIR, "data", "space_city_real_elevation.json")
        self.mask = None
        if os.path.isfile(elev_path):
            ed = json.load(open(elev_path, encoding="utf-8"))
            if "nav3d_rle_b64" in ed:
                self.step = int(ed["nav3d_step"])
                self.gw = int(ed["nav3d_gw"])
                self.gh = int(ed["nav3d_gh"])
                raw_rle = base64.b64decode(ed["nav3d_rle_b64"])
                out = bytearray()
                for i in range(0, len(raw_rle), 2):
                    out.extend([raw_rle[i + 1]] * raw_rle[i])
                self.mask = bytes(out)
            self.wall_top_dm = ed.get("wall_top_decimeters")
            self.upper_slab_dm = ed.get("upper_slab_decimeters")
            self.ground_dm = ed.get("ground_z_decimeters")
        else:
            self.wall_top_dm = None
            self.upper_slab_dm = None
            self.ground_dm = None
        if self.mask is None:
            self.step = 16
            self.gw = self.w // self.step + 1
            self.gh = self.h // self.step + 1
            border, buildings, waters = data["border"], data["buildings"], data["waters"]
            g = [[False] * self.gw for _ in range(self.gh)]
            for gy in range(self.gh):
                py = gy * self.step
                for gx in range(self.gw):
                    px = gx * self.step
                    if pip(px, py, border) and not any(pip(px, py, b) for b in buildings) and not any(pip(px, py, w) for w in waters):
                        g[gy][gx] = True
            m = bytearray(self.gw * self.gh)
            for gy in range(self.gh):
                for gx in range(self.gw):
                    if not g[gy][gx]:
                        continue
                    bits = 0
                    for di, (dx, dy, _) in enumerate(self.DIRS):
                        nx, ny = gx + dx, gy + dy
                        if 0 <= nx < self.gw and 0 <= ny < self.gh and g[ny][nx]:
                            bits |= (1 << di)
                    m[gy * self.gw + gx] = bits
            self.mask = bytes(m)

    def snap_cell(self, x, y):
        gx = max(0, min(self.gw - 1, int(round(x / self.step))))
        gy = max(0, min(self.gh - 1, int(round(y / self.step))))
        if self.mask[gy * self.gw + gx] > 0:
            return gx, gy
        best_d, best = 1e9, (gx, gy)
        for r in range(1, 26):
            found = False
            for dy in range(-r, r + 1):
                ny = gy + dy
                if ny < 0 or ny >= self.gh:
                    continue
                for dx in range(-r, r + 1):
                    if abs(dx) != r and abs(dy) != r:
                        continue
                    nx = gx + dx
                    if 0 <= nx < self.gw and self.mask[ny * self.gw + nx] > 0:
                        d = (nx * self.step - x) ** 2 + (ny * self.step - y) ** 2
                        if d < best_d:
                            best_d, best, found = d, (nx, ny), True
            if found:
                return best
        return best

    def snap_xy(self, x, y):
        gx, gy = self.snap_cell(x, y)
        return float(gx * self.step), float(gy * self.step)

    def can_direct_walk(self, x1, y1, x2, y2):
        dist = math.hypot(x2 - x1, y2 - y1)
        if dist < 0.5:
            gx, gy = max(0, min(self.gw - 1, int(round(x1 / self.step)))), max(0, min(self.gh - 1, int(round(y1 / self.step))))
            return self.mask[gy * self.gw + gx] > 0
        n_sub = max(2, int(math.ceil(dist / (self.step * 0.45))))
        pgx = max(0, min(self.gw - 1, int(round(x1 / self.step))))
        pgy = max(0, min(self.gh - 1, int(round(y1 / self.step))))
        if self.mask[pgy * self.gw + pgx] == 0:
            return False
        for i in range(1, n_sub + 1):
            u = i / n_sub
            cgx = max(0, min(self.gw - 1, int(round((x1 + (x2 - x1) * u) / self.step))))
            cgy = max(0, min(self.gh - 1, int(round((y1 + (y2 - y1) * u) / self.step))))
            if cgx == pgx and cgy == pgy:
                continue
            dx, dy = cgx - pgx, cgy - pgy
            bit = self.DIR_BIT.get((dx, dy), 0)
            if bit == 0 or not (self.mask[pgy * self.gw + pgx] & bit):
                return False
            pgx, pgy = cgx, cgy
        return True

    def clamp_step(self, x0, y0, x1, y1):
        if self.can_direct_walk(x0, y0, x1, y1):
            return x1, y1, True
        if self.can_direct_walk(x0, y0, x1, y0):
            return x1, y0, False
        if self.can_direct_walk(x0, y0, x0, y1):
            return x0, y1, False
        return x0, y0, False

    @staticmethod
    def _sample_dm(grid_dm, px, py):
        if not grid_dm:
            return 0.0
        gh = len(grid_dm)
        gw = len(grid_dm[0])
        xi = max(0, min(gw - 1, int(px // 10)))
        yi = max(0, min(gh - 1, int(py // 10)))
        return grid_dm[yi][xi] * 0.1

    def los(self, x1, y1, x2, y2, smokes, z1=0.0, z2=0.0):
        return self.los_3d(x1, y1, z1, x2, y2, z2, smokes)

    def los_3d(self, x1, y1, z1, x2, y2, z2, smokes):
        dist = math.hypot(x2 - x1, y2 - y1)
        if dist < 7.0:
            return abs(z1 - z2) < 3.2
        for sm in smokes:
            dx, dy = x2 - x1, y2 - y1
            t = max(0.0, min(1.0, ((sm["x"] - x1) * dx + (sm["y"] - y1) * dy) / (dist * dist)))
            sz = sm.get("z", 0.0)
            rz = z1 + (z2 - z1) * t
            if math.hypot(x1 + t * dx - sm["x"], y1 + t * dy - sm["y"]) < sm["r"] and abs(rz - sz) < 4.5:
                return False
        # Same-floor engagement uses exact 281x371 8-dir 3D wall passability graph
        if abs(z1 - z2) < 2.2 or not self.wall_top_dm:
            return self.can_direct_walk(x1, y1, x2, y2)
        # True 3D diagonal multi-floor raycast (e.g. CEO 4F +11m -> 1F courtyard, Control 2F +6m -> bridge)
        gz1 = self._sample_dm(self.ground_dm, x1, y1) + z1
        gz2 = self._sample_dm(self.ground_dm, x2, y2) + z2
        eye1 = gz1 + 1.54
        chest2 = gz2 + 1.24
        z_lo = min(eye1, chest2)
        z_hi = max(eye1, chest2)
        n_steps = max(4, int(dist // 7.5))
        for i in range(1, n_steps):
            u = i / n_steps
            px = x1 + (x2 - x1) * u
            py = y1 + (y2 - y1) * u
            rz = eye1 + (chest2 - eye1) * u
            # Check solid intermediate floor/ceiling slab blocking diagonal cross-floor shot
            if self.upper_slab_dm:
                slab_z = self._sample_dm(self.upper_slab_dm, px, py)
                if slab_z > -50.0 and (z_lo + 0.45) < slab_z < (z_hi - 0.35) and abs(rz - slab_z) < 0.85:
                    return False
            # If 1F grid edge is blocked here, verify whether our 3D elevated ray clears the real wall top!
            gx = max(0, min(self.gw - 1, int(round(px / self.step))))
            gy = max(0, min(self.gh - 1, int(round(py / self.step))))
            if self.mask[gy * self.gw + gx] == 0:
                wtop = self._sample_dm(self.wall_top_dm, px, py)
                if rz <= wtop + 0.18:
                    return False
        return True

    def detect_cover_lean(self, x, y, yaw):
        # Probe +-90 deg lateral cover within ~3.0m (6.6px): lean out away from wall corner!
        lx = x + math.cos(yaw - math.pi * 0.5) * 6.6
        ly = y + math.sin(yaw - math.pi * 0.5) * 6.6
        rx = x + math.cos(yaw + math.pi * 0.5) * 6.6
        ry = y + math.sin(yaw + math.pi * 0.5) * 6.6
        l_open = self.can_direct_walk(x, y, lx, ly)
        r_open = self.can_direct_walk(x, y, rx, ry)
        if not l_open and r_open:
            return 1   # E-Peek right around left-side wall/doorframe
        if not r_open and l_open:
            return -1  # Q-Peek left around right-side wall/doorframe
        return 0

    def astar(self, sx, sy, tx, ty):
        sgx, sgy = self.snap_cell(sx, sy)
        tgx, tgy = self.snap_cell(tx, ty)
        if (sgx, sgy) == (tgx, tgy):
            return [(float(tgx * self.step), float(tgy * self.step))]
        gw = self.gw
        start_i = sgy * gw + sgx
        goal_i = tgy * gw + tgx
        pq = [(0.0, start_i)]
        g_cost = {start_i: 0.0}
        parent = {}
        best_i = start_i
        best_h = math.hypot(tgx - sgx, tgy - sgy)
        mask = self.mask
        dirs = self.DIRS
        iters = 0
        while pq and iters < 48000:
            iters += 1
            _, cur_i = heapq.heappop(pq)
            if cur_i == goal_i:
                best_i = cur_i
                break
            m = mask[cur_i]
            if m == 0:
                continue
            cx, cy = cur_i % gw, cur_i // gw
            cg = g_cost[cur_i]
            for di in range(8):
                if not (m & (1 << di)):
                    continue
                dx, dy, c = dirs[di]
                nx, ny = cx + dx, cy + dy
                ni = ny * gw + nx
                ng = cg + c
                if ng < g_cost.get(ni, 1e9):
                    g_cost[ni] = ng
                    parent[ni] = cur_i
                    adx, ady = abs(tgx - nx), abs(tgy - ny)
                    h = (adx + ady) + (1.4142 - 2.0) * min(adx, ady)
                    if h < best_h:
                        best_h = h
                        best_i = ni
                    heapq.heappush(pq, (ng + h * 1.12, ni))
        nodes = []
        ci = best_i
        while ci in parent:
            nodes.append((ci % gw, ci // gw))
            ci = parent[ci]
        nodes.reverse()
        if not nodes:
            return [(float(sgx * self.step), float(sgy * self.step))]
        # Collinear-only run compression: NEVER cuts wall corners or doorway frames!
        pruned = []
        px, py = sgx, sgy
        for i, (nx, ny) in enumerate(nodes):
            if i + 1 < len(nodes):
                nnx, nny = nodes[i + 1]
                if (nx - px, ny - py) == (nnx - nx, nny - ny):
                    px, py = nx, ny
                    continue
            pruned.append((float(nx * self.step), float(ny * self.step)))
            px, py = nx, ny
        return pruned

    def advance_along_path(self, x, y, path, move_dist, cur_yaw):
        rem = move_dist
        cx, cy, yaw = float(x), float(y), cur_yaw
        while rem > 1e-4 and path:
            wx, wy = path[0]
            dx, dy = wx - cx, wy - cy
            d = math.hypot(dx, dy)
            if d <= 1e-4:
                path.pop(0)
                continue
            yaw = math.atan2(dy, dx)
            if d <= rem:
                nx, ny, ok = self.clamp_step(cx, cy, wx, wy)
                cx, cy = nx, ny
                rem -= d
                path.pop(0)
                if not ok:
                    break
            else:
                tx, ty = cx + (dx / d) * rem, cy + (dy / d) * rem
                nx, ny, _ = self.clamp_step(cx, cy, tx, ty)
                cx, cy = nx, ny
                rem = 0.0
        return cx, cy, yaw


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
    npc_rng = random.Random(seed + 999)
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
            "x": nav.snap_xy(sp["x"], sp["y"])[0],
            "y": nav.snap_xy(sp["x"], sp["y"])[1],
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
            "sub_cd": 3.5,
            "knockdown_until": 0.0,
            "blind_until": 0.0,
            "silence_until": 0.0,
            "bleed_until": 0.0,
            "cast_pose": "",
            "cast_until": 0.0,
            "inspect_item": "",
            "inspect_val": 0,
            "inspect_until": 0.0,
            "lean_dir": 0,
            "lean_until": 0.0,
            "crouch_until": 0.0,
            "red_pulls": 0,
            "armor_breaks": 0,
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
        "fire_zones": [],
        "npcs": [
            {
                "id": sp["id"],
                "name": sp["name"],
                "role": sp["role"],
                "home_x": nav.snap_xy(landmarks[sp["lm"]]["x"] + sp["ox"], landmarks[sp["lm"]]["y"] + sp["oy"])[0],
                "home_y": nav.snap_xy(landmarks[sp["lm"]]["x"] + sp["ox"], landmarks[sp["lm"]]["y"] + sp["oy"])[1],
                "x": nav.snap_xy(landmarks[sp["lm"]]["x"] + sp["ox"], landmarks[sp["lm"]]["y"] + sp["oy"])[0],
                "y": nav.snap_xy(landmarks[sp["lm"]]["x"] + sp["ox"], landmarks[sp["lm"]]["y"] + sp["oy"])[1],
                "z_m": float(sp["z"]),
                "fl": sp["fl"],
                "yaw": (i * 1.1) % 6.28,
                "hp": float(sp["hp"]),
                "max_hp": float(sp["hp"]),
                "alive": True,
                "firing_until": 0.0,
                "cd": 2.0 + (i % 4),
                "phase": float(i) * 0.9,
            }
            for i, sp in enumerate(HAAVK_NPC_SPECS)
            if sp["lm"] in landmarks
        ],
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
            ag["red_pulls"] = ag.get("red_pulls", 0) + 1
            r_line = ag["reactive_lines"].get("on_big_red")
            if r_line:
                ag["monologue"] = r_line
            now_t = world["time"]
            if ag["firing_until"] <= now_t:
                ag["cast_pose"] = "inspect_red"
                ag["cast_until"] = now_t + 3.6
            ag["inspect_item"] = item["name"]
            ag["inspect_val"] = item["value"]
            ag["inspect_until"] = now_t + 3.6
            world["skills"].append({
                "k": "red_inspect", "owner": ag["id"], "item": item["name"], "val": item["value"],
                "x": round(ag["x"], 1), "y": round(ag["y"], 1), "z": round(ag.get("z_m", 0.0), 1),
                "end_t": now_t + 3.6
            })
            box_tag = "双手检视后秒锁3×3安全箱" if into_safe else "检视后装入背包"
            log_ev("red_loot", f"{ag['display_name']}({ag['operator']}) 摸出大红【{item['name']}】(+{item['value']:,} · {box_tag})！", ag["id"], 94)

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
        world["fire_zones"] = [fz for fz in world["fire_zones"] if fz["end_t"] > t]
        for fz in world["fire_zones"]:
            for victim in active_agents:
                if victim["id"] != fz["owner"] and math.hypot(victim["x"] - fz["x"], victim["y"] - fz["y"]) <= fz["r"]:
                    victim["hp"] = max(6.0, victim["hp"] - 3.2 * dt)
            for vnpc in world["npcs"]:
                if vnpc["alive"] and math.hypot(vnpc["x"] - fz["x"], vnpc["y"] - fz["y"]) <= fz["r"]:
                    vnpc["hp"] -= 9.0 * dt
                    if vnpc["hp"] <= 0:
                        vnpc["alive"] = False
                        vnpc["hp"] = 0.0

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
            ag["sub_cd"] = max(0.0, ag["sub_cd"] - dt)
            ag["heal_cd"] = max(0.0, ag["heal_cd"] - dt)
            ag["combat_cd"] = max(0.0, ag["combat_cd"] - dt)
            ag["loot_cd"] = max(0.0, ag["loot_cd"] - dt)
            ag["scan_active"] = False
            is_silenced = ag["silence_until"] > t
            is_bleeding = ag["bleed_until"] > t
            is_knocked = ag["knockdown_until"] > t
            is_blinded = ag["blind_until"] > t

            if is_bleeding:
                ag["hp"] = max(5.0, ag["hp"] - 1.5 * dt)

            # Knocked-down operators (hit by Vyron's Tiger-Crouch Cannon) are stunned on the floor and cannot move or shoot!
            if is_knocked:
                ag["firing_until"] = 0.0
                continue

            # Retreat & Heal threshold (Nox's Whirlwind Blade bleed halves healing & extends medkit duration!)
            if ag["hp"] <= ag["retreat_hp"] and ag["heal_cd"] <= 0 and not (ag["operator"] == "蜂医" and is_silenced):
                base_heal = 52.0 if ag["operator"] == "蜂医" else 42.0
                if is_bleeding:
                    base_heal *= 0.50
                ag["hp"] = min(100.0, ag["hp"] + base_heal)
                ag["armor_dur"] = min(115.0, ag["armor_dur"] + (14.0 if is_bleeding else 25.0))
                ag["heal_cd"] = 10.0 if ag["operator"] == "蜂医" else 15.0
                ag["healing_until"] = t + (5.8 if is_bleeding else 3.6)
                if ag["operator"] == "蜂医":
                    ag["cast_pose"] = "left_cannon"
                    ag["cast_until"] = t + 2.4
                    world["skills"].append({"k": "stinger_heal", "owner": ag["id"], "x": round(ag["x"],1), "y": round(ag["y"],1), "z": round(ag.get("z_m",0),1), "end_t": t + 4.0})
                low_line = ag["reactive_lines"].get("on_low_hp")
                if low_line:
                    ag["monologue"] = low_line

            if t >= ag["next_think_t"] or not ag["path"]:
                dec = decide_action(ag, world, rng, provider=provider, playbooks=playbooks, cli_bin=cli_bin)
                ag["action"] = dec["action"]
                ag["posture"] = dec.get("posture", "stealth")
                ag["ult_policy"] = dec.get("ult_policy", "cast_now")
                ag["target_landmark"] = dec["target_landmark"]
                ag["monologue"] = dec["monologue"]
                tgt = landmarks.get(ag["target_landmark"], landmarks["poi_ceo"])
                ag["near_poi"] = tgt["label"]
                ag["path"] = nav.astar(ag["x"], ag["y"], tgt["x"] + rng.uniform(-10, 10), tgt["y"] + rng.uniform(-10, 10))
                ag["next_think_t"] = t + rng.uniform(16.0, 28.0)

            # Move along wall-free 3D A* polyline without cutting wall corners or doorways
            if ag["path"]:
                spd_mult = 1.16 if ag["posture"] == "rush" else (0.88 if ag["posture"] == "stealth" else 1.0)
                speed = 7.8 * spd_mult * dt
                ag["x"], ag["y"], ag["yaw"] = nav.advance_along_path(ag["x"], ag["y"], ag["path"], speed, ag["yaw"])

            # Update continuous multi-floor Elevation `z_m` (1F / Stair Ramp / 2F +4.5m & +6.0m / 4F +12.0m)
            ag["z_m"], ag["floor_label"] = compute_smooth_elevation(ag["x"], ag["y"], landmarks)
            ag["combat_z"] = compute_combat_elevation(ag["x"], ag["y"], landmarks)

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
                        ag["cast_pose"] = "throw"; ag["cast_until"] = t + 2.2; world["cement_covers"].append({"x": ag["x"], "y": ag["y"], "z": round(ag.get("z_m",0),1), "yaw": round(ag.get("yaw",0),2), "owner": ag["id"], "end_t": t + 65.0})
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
                        ag["cast_pose"] = "point_drone" if ag["operator"] == "骇爪" else "bow_draw"
                        ag["cast_until"] = t + 2.6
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
                        world["smokes"].append({"x": ag["x"], "y": ag["y"], "z": round(ag.get("z_m",0),1), "r": 54.0, "end_t": t + 14.0})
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
                if bd < 120 and nav.los_3d(ag["x"], ag["y"], ag.get("z_m", 0.0), boss["x"], boss["y"], 0.0, world["smokes"]):
                    boss["strike_cd"] -= dt
                    if boss["strike_cd"] <= 0 and any(tk["alive"] for tk in boss["tanks"]):
                        boss["strike_cd"] = 20.0
                        world["yellow_strikes"].append({"x": ag["x"], "y": ag["y"], "z": round(ag.get("z_m",0),1), "hit_t": t + 10.0})
                    if rng.random() < 0.16:
                        sniper_dmg = 22.0 if ag["helmet_tier"] >= 6 else 29.0
                        ag["hp"] -= sniper_dmg
                        world["tracers"].append({"x1": round(boss["x"], 1), "y1": round(boss["y"], 1), "z1": 0.0, "x2": round(ag["x"], 1), "y2": round(ag["y"], 1), "z2": round(ag["z_m"], 1), "c": "#ef4444"})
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
                            pose_map = {"威龙": "throw", "露娜": "bow_draw", "红狼": "left_cannon", "乌鲁鲁": "launcher"}
                            ag["cast_pose"] = pose_map.get(ag["operator"], "throw"); ag["cast_until"] = t + 2.4
                            world["skills"].append({"k": sk_map.get(ag["operator"], "vyron_bomb"), "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(alive_tanks[0]["x"],1), "y2": round(alive_tanks[0]["y"],1), "z2": 0.0, "end_t": t + 6.0})
                            world["tracers"].append({"x1": round(ag["x"], 1), "y1": round(ag["y"], 1), "z1": round(ag["z_m"], 1), "x2": round(alive_tanks[0]["x"], 1), "y2": round(alive_tanks[0]["y"], 1), "z2": 0.0, "c": ag["color"]})
                            if alive_tanks[0]["hp"] <= 0:
                                alive_tanks[0]["alive"] = False
                                log_ev("boss_tank", f"{ag['display_name']}({ag['operator']}) 释放【{skill_tag}】炸毁德穆兰无敌遥控战车！", ag["id"], 89)
                    else:
                        boss["hp"] -= 78.0
                        world["tracers"].append({"x1": round(ag["x"], 1), "y1": round(ag["y"], 1), "z1": round(ag["z_m"], 1), "x2": round(boss["x"], 1), "y2": round(boss["y"], 1), "z2": 0.0, "c": ag["color"]})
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
                    if dist_m <= 58.0 and nav.los_3d(ag["x"], ag["y"], ag.get("z_m", 0.0), other["x"], other["y"], other.get("z_m", 0.0), world["smokes"]):
                        ag["yaw"] = math.atan2(other["y"] - ag["y"], other["x"] - ag["x"])
                        ag["combat_cd"] = 5.5
                        ag["firing_until"] = t + 3.2
                        # Tactical Q/E Cover Lean Peek & Crouch Recoil Brace!
                        ag_lean = nav.detect_cover_lean(ag["x"], ag["y"], ag["yaw"])
                        if ag_lean != 0:
                            ag["lean_dir"] = ag_lean
                            ag["lean_until"] = t + 3.2
                        elif ag["cement_cover_until"] > t or (18.0 <= dist_m <= 42.0):
                            ag["crouch_until"] = t + 3.0
                        oth_yaw = math.atan2(ag["y"] - other["y"], ag["x"] - other["x"])
                        oth_lean = nav.detect_cover_lean(other["x"], other["y"], oth_yaw)
                        if oth_lean != 0:
                            other["lean_dir"] = oth_lean
                            other["lean_until"] = t + 2.8
                        elif other["cement_cover_until"] > t:
                            other["crouch_until"] = t + 2.8
                        extra_skill_dmg = 0.0
                        if not is_silenced:
                            if ag["operator"] == "无名":
                                world["skills"].append({"k": "nox_stealth", "owner": ag["id"], "x": round(ag["x"],1), "y": round(ag["y"],1), "z": round(ag.get("z_m",0),1), "end_t": t + 6.0})
                                if ag["sub_cd"] <= 0 and dist_m <= 40.0:
                                    ag["sub_cd"] = 16.0
                                    ag["cast_pose"] = "point_drone"; ag["cast_until"] = t + 2.4
                                    other["bleed_until"] = t + 9.5
                                    extra_skill_dmg += 7.0
                                    world["skills"].append({"k": "nox_blade", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(other["x"],1), "y2": round(other["y"],1), "z2": round(other.get("z_m",0),1), "end_t": t + 4.5})
                                    log_ev("skill_counter", f"{ag['display_name']}(无名) 放出【旋刃飞行器】割伤 {other['display_name']}({other['operator']})，触发9.5秒重伤流血禁疗！", ag["id"], 88)
                            elif ag["operator"] == "威龙":
                                if dist_m < 34.0:
                                    world["skills"].append({"k": "vyron_dash", "owner": ag["id"], "x": round(ag["x"],1), "y": round(ag["y"],1), "z": round(ag.get("z_m",0),1), "yaw": round(ag["yaw"],2), "end_t": t + 4.0})
                                if ag["sub_cd"] <= 0 and dist_m <= 28.0:
                                    ag["sub_cd"] = 16.0
                                    ag["cast_pose"] = "launcher"; ag["cast_until"] = t + 2.4
                                    other["knockdown_until"] = t + 2.6
                                    extra_skill_dmg += 8.0
                                    world["skills"].append({"k": "vyron_knockdown", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(other["x"],1), "y2": round(other["y"],1), "z2": round(other.get("z_m",0),1), "end_t": t + 4.0})
                                    log_ev("skill_counter", f"{ag['display_name']}(威龙) 贴脸轰出【虎蹲炮】，高压气浪直接把 {other['display_name']}({other['operator']}) 震翻躺地 2.6 秒！", ag["id"], 91)
                            elif ag["operator"] == "骇爪" and ag["sub_cd"] <= 0:
                                ag["sub_cd"] = 15.0
                                ag["cast_pose"] = "throw"; ag["cast_until"] = t + 2.4
                                if dist_m <= 26.0:
                                    other["silence_until"] = t + 8.5
                                    extra_skill_dmg += 9.0
                                    world["skills"].append({"k": "hackclaw_knife", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(other["x"],1), "y2": round(other["y"],1), "z2": round(other.get("z_m",0),1), "end_t": t + 4.0})
                                    log_ev("skill_counter", f"{ag['display_name']}(骇爪) 甩出【数据飞刀】命中 {other['display_name']}({other['operator']})，骇入封锁其全部技能 8.5 秒！", ag["id"], 90)
                                else:
                                    other["blind_until"] = t + 3.2
                                    world["skills"].append({"k": "hackclaw_flash", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(other["x"],1), "y2": round(other["y"],1), "z2": round(other.get("z_m",0),1), "end_t": t + 4.2})
                                    log_ev("skill_counter", f"{ag['display_name']}(骇爪) 放出【闪光巡飞器】贴脸爆闪，{other['display_name']}({other['operator']}) 捂眼致盲 3.2 秒！", ag["id"], 89)
                            elif ag["operator"] == "乌鲁鲁":
                                if ag["skill_cd"] <= 0 and (ag.get("ult_policy") != "hold_ambush" or dist_m <= 36.0):
                                    ag["skill_cd"] = 18.0
                                    ag["cast_pose"] = "launcher"; ag["cast_until"] = t + 2.6
                                    extra_skill_dmg += 10.0
                                    world["skills"].append({"k": "uluru_missile", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(other["x"],1), "y2": round(other["y"],1), "z2": round(other.get("z_m",0),1), "end_t": t + 6.0})
                                elif ag["sub_cd"] <= 0 and dist_m <= 42.0:
                                    ag["sub_cd"] = 20.0
                                    ag["cast_pose"] = "throw"; ag["cast_until"] = t + 2.4
                                    world["fire_zones"].append({"x": round(other["x"],1), "y": round(other["y"],1), "z": round(other.get("z_m",0),1), "r": 36.0, "owner": ag["id"], "end_t": t + 9.0})
                                    world["skills"].append({"k": "uluru_incendiary", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(other["x"],1), "y2": round(other["y"],1), "z2": round(other.get("z_m",0),1), "end_t": t + 5.0})
                                    log_ev("skill_counter", f"{ag['display_name']}(乌鲁鲁) 投掷【复合型燃烧弹】铺开火海，逼出掩体后的 {other['display_name']}({other['operator']})！", ag["id"], 88)
                            elif ag["operator"] == "红狼" and ag["sub_cd"] <= 0 and dist_m <= 40.0:
                                ag["sub_cd"] = 18.0
                                ag["cast_pose"] = "left_cannon"; ag["cast_until"] = t + 2.4
                                extra_skill_dmg += 7.0
                                # Triple Blaster explosion disperses nearby enemy smokes!
                                world["smokes"] = [s for s in world["smokes"] if math.hypot(s["x"] - other["x"], s["y"] - other["y"]) > 60.0]
                                world["skills"].append({"k": "dwolf_cannon", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(other["x"],1), "y2": round(other["y"],1), "z2": round(other.get("z_m",0),1), "end_t": t + 4.5})
                            elif ag["operator"] == "露娜" and ag["sub_cd"] <= 0:
                                ag["sub_cd"] = 17.0
                                ag["cast_pose"] = "bow_draw"; ag["cast_until"] = t + 2.5
                                extra_skill_dmg += 6.0
                                world["skills"].append({"k": "luna_volt", "owner": ag["id"], "x1": round(ag["x"],1), "y1": round(ag["y"],1), "z1": round(ag.get("z_m",0),1), "x2": round(other["x"],1), "y2": round(other["y"],1), "z2": round(other.get("z_m",0),1), "end_t": t + 5.0})
                        band_m = str(min(80, int(round(dist_m / 10.0) * 10)))
                        ttk_ms = ag["weapon"]["ttk_ms"].get(band_m, 440.0)

                        # Modifiers: Armor Tier + 2.5D High-Ground + Nox Silent Ambush + Uluru Cement Cover
                        armor_mult = 1.18 if other["armor_tier"] >= 6 else (1.0 if other["armor_tier"] == 5 else 0.85)
                        elev_bonus = 1.20 if (ag.get("combat_z", 0) - other.get("combat_z", 0)) >= 3.0 else (0.86 if (other.get("combat_z", 0) - ag.get("combat_z", 0)) >= 3.0 else 1.0)
                        stealth_bonus = 1.26 if (ag["stealth_jam_skill"] and dist_m <= 22.0 and not other.get("scan_active")) else 1.0
                        cover_mitigation = 0.75 if other["cement_cover_until"] > t else 1.0

                        blind_mult = 0.38 if is_blinded else 1.0
                        if is_blinded:
                            ag["yaw"] += math.sin(t * 13.0) * 0.85
                        peek_mit = 0.90 if (other.get("lean_until", 0.0) > t or other.get("crouch_until", 0.0) > t) else 1.0
                        burst_dmg = ((420.0 / max(180.0, ttk_ms)) * 22.5 / armor_mult * elev_bonus * stealth_bonus * cover_mitigation * peek_mit * blind_mult * rng.uniform(0.80, 1.22)) + extra_skill_dmg
                        prev_arm = other["armor_dur"]
                        other["armor_dur"] = max(0.0, other["armor_dur"] - burst_dmg * 0.65)
                        if prev_arm > 0.0 and other["armor_dur"] <= 0.0:
                            ag["armor_breaks"] = ag.get("armor_breaks", 0) + 1
                            world["skills"].append({
                                "k": "armor_break", "owner": other["id"], "tier": other["armor_tier"],
                                "x": round(other["x"], 1), "y": round(other["y"], 1), "z": round(other.get("z_m", 0.0), 1),
                                "end_t": t + 2.6
                            })
                            log_ev("armor_break", f"💥 碎甲！{ag['display_name']}({ag['operator']}) 打碎了 {other['display_name']}({other['operator']}) 的 {other['armor_tier']}级护甲！", ag["id"], 87)
                        other["hp"] -= burst_dmg * (0.72 if other["armor_dur"] > 0 else 1.14)
                        world["tracers"].append({"x1": round(ag["x"], 1), "y1": round(ag["y"], 1), "z1": round(ag["z_m"], 1), "x2": round(other["x"], 1), "y2": round(other["y"], 1), "z2": round(other["z_m"], 1), "c": ag["color"]})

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
                            if other["smoke_skill"] and other["skill_cd"] <= 0 and other["silence_until"] <= t:
                                other["skill_cd"] = 22.0
                                world["smokes"].append({"x": other["x"], "y": other["y"], "z": round(other.get("z_m",0),1), "r": 52.0, "end_t": t + 14.0})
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

        # Update 12 Haavk Guard Squad PvE AI Soldiers (patrols 1F & 2F floors, engages nearby operators, drops Haavk supplies)
        if t >= 420.0 and not world.get("mid_npcs_spawned"):
            world["mid_npcs_spawned"] = True
            for n in world["npcs"]:
                if not n["alive"] and n["id"] in ("hv_ctrl_1f", "hv_ceo_4f", "hv_bridge_2f", "hv_work_1f"):
                    n["alive"] = True
                    n["hp"] = n["max_hp"]
            log_ev("pve_wave", "哈夫克集团增援小队乘索降抵达中控1F、总裁4F连廊与跨海大桥！", None, 72)

        if asc["state"] in ("taken_bait", "defending") and not world.get("asc_npcs_spawned"):
            world["asc_npcs_spawned"] = True
            for k_idx, (ox, oy) in enumerate([(-16.0, -14.0), (18.0, 12.0)]):
                if f"hv_asc_wave_{k_idx}" not in {n["id"] for n in world["npcs"]}:
                    world["npcs"].append({
                        "id": f"hv_asc_wave_{k_idx}",
                        "name": "哈夫克飞升喷火兵" if k_idx == 0 else "哈夫克飞升火箭兵",
                        "role": "flamer" if k_idx == 0 else "rpg",
                        "home_x": nav.snap_xy(landmarks["extract_rocket"]["x"] + ox, landmarks["extract_rocket"]["y"] + oy)[0],
                        "home_y": nav.snap_xy(landmarks["extract_rocket"]["x"] + ox, landmarks["extract_rocket"]["y"] + oy)[1],
                        "x": nav.snap_xy(landmarks["extract_rocket"]["x"] + ox, landmarks["extract_rocket"]["y"] + oy)[0],
                        "y": nav.snap_xy(landmarks["extract_rocket"]["x"] + ox, landmarks["extract_rocket"]["y"] + oy)[1],
                        "z_m": 3.0,
                        "fl": "火箭发射台",
                        "yaw": 1.57,
                        "hp": 140.0,
                        "max_hp": 140.0,
                        "alive": True,
                        "firing_until": 0.0,
                        "cd": 2.0,
                        "phase": float(k_idx) * 1.5,
                    })

        for npc in world["npcs"]:
            if not npc["alive"]:
                continue
            npc["cd"] = max(0.0, npc["cd"] - dt)
            # Local tactical patrol walk (~1.8 m/s slow guard patrol)
            pat_dir = npc.get("pat_dir", 1.0)
            npc["pat_t"] = npc.get("pat_t", npc["phase"]) + 0.26 * dt * pat_dir
            pat_ang = npc["pat_t"]
            tx_n = npc["home_x"] + math.cos(pat_ang) * 8.5
            ty_n = npc["home_y"] + math.sin(pat_ang) * 7.0
            if npc["firing_until"] <= t:
                nx_n = npc["x"] + (tx_n - npc["x"]) * min(1.0, 0.42 * dt)
                ny_n = npc["y"] + (ty_n - npc["y"]) * min(1.0, 0.42 * dt)
                cx_n, cy_n, ok_n = nav.clamp_step(npc["x"], npc["y"], nx_n, ny_n)
                if not ok_n:
                    npc["pat_dir"] = -pat_dir
                if math.hypot(cx_n - npc["x"], cy_n - npc["y"]) > 0.15:
                    npc["yaw"] = math.atan2(cy_n - npc["y"], cx_n - npc["x"])
                npc["x"], npc["y"] = cx_n, cy_n

            # Check engagement with nearest visible operator
            nearest_op = None
            nearest_d = 1e9
            for ag in active_agents:
                dn = math.hypot(ag["x"] - npc["x"], ag["y"] - npc["y"])
                if dn < 68.0 and dn < nearest_d and nav.los_3d(npc["x"], npc["y"], npc.get("z_m", 0.0), ag["x"], ag["y"], ag.get("z_m", 0.0), world["smokes"]):
                    nearest_d = dn
                    nearest_op = ag
            if nearest_op and npc["cd"] <= 0:
                npc["cd"] = 4.5
                npc["yaw"] = math.atan2(nearest_op["y"] - npc["y"], nearest_op["x"] - npc["x"])
                npc["firing_until"] = t + 1.8
                # Haavk Elite Skill Casts: Flamethrower fire cone, RPG rocket, or Frag Grenade arc!
                if npc["role"] == "flamer" and nearest_d < 42.0:
                    world["skills"].append({
                        "k": "haavk_flame", "owner": npc["id"],
                        "x1": round(npc["x"], 1), "y1": round(npc["y"], 1),
                        "x2": round(nearest_op["x"], 1), "y2": round(nearest_op["y"], 1),
                        "z": round(npc["z_m"], 1), "end_t": t + 3.5
                    })
                elif npc["role"] in ("rpg", "grenadier"):
                    sk_k = "haavk_rpg" if npc["role"] == "rpg" else "haavk_grenade"
                    world["skills"].append({
                        "k": sk_k, "owner": npc["id"],
                        "x1": round(npc["x"], 1), "y1": round(npc["y"], 1),
                        "x2": round(nearest_op["x"], 1), "y2": round(nearest_op["y"], 1),
                        "z": round(nearest_op["z_m"], 1), "end_t": t + 3.5
                    })

                # Haavk guard fires warning/suppression burst; operator returns lethal fire!
                world["tracers"].append({
                    "x1": round(npc["x"], 1), "y1": round(npc["y"], 1), "z1": round(npc["z_m"], 1),
                    "x2": round(nearest_op["x"], 1), "y2": round(nearest_op["y"], 1), "z2": round(nearest_op["z_m"], 1),
                    "c": "#c084fc"
                })
                # Operator counter-fires & casts tactical sub-skills against Haavk elite guards!
                shield_mit = 0.58 if npc["role"] == "shield" else 1.0
                pve_bonus = 0.0
                if nearest_op["sub_cd"] <= 0 and nearest_op["silence_until"] <= t:
                    if nearest_op["operator"] == "骇爪":
                        nearest_op["sub_cd"] = 14.0
                        nearest_op["cast_pose"] = "throw"; nearest_op["cast_until"] = t + 2.2
                        pve_bonus = 120.0  # Silent Data-Knife assassination on Haavk guard!
                        world["skills"].append({"k": "hackclaw_knife", "owner": nearest_op["id"], "x1": round(nearest_op["x"],1), "y1": round(nearest_op["y"],1), "z1": round(nearest_op.get("z_m",0),1), "x2": round(npc["x"],1), "y2": round(npc["y"],1), "z2": round(npc.get("z_m",0),1), "end_t": t + 3.6})
                    elif nearest_op["operator"] == "威龙" and npc["role"] == "shield":
                        nearest_op["sub_cd"] = 15.0
                        nearest_op["cast_pose"] = "launcher"; nearest_op["cast_until"] = t + 2.2
                        shield_mit = 1.0; pve_bonus = 55.0  # Tiger-Crouch blasts riot shield open!
                        world["skills"].append({"k": "vyron_knockdown", "owner": nearest_op["id"], "x1": round(nearest_op["x"],1), "y1": round(nearest_op["y"],1), "z1": round(nearest_op.get("z_m",0),1), "x2": round(npc["x"],1), "y2": round(npc["y"],1), "z2": round(npc.get("z_m",0),1), "end_t": t + 3.6})
                    elif nearest_op["operator"] == "乌鲁鲁" and npc["role"] in ("shield", "heavy"):
                        nearest_op["sub_cd"] = 18.0
                        nearest_op["cast_pose"] = "throw"; nearest_op["cast_until"] = t + 2.2
                        world["fire_zones"].append({"x": round(npc["x"],1), "y": round(npc["y"],1), "z": round(npc.get("z_m",0),1), "r": 34.0, "owner": nearest_op["id"], "end_t": t + 8.0})
                        world["skills"].append({"k": "uluru_incendiary", "owner": nearest_op["id"], "x1": round(nearest_op["x"],1), "y1": round(nearest_op["y"],1), "z1": round(nearest_op.get("z_m",0),1), "x2": round(npc["x"],1), "y2": round(npc["y"],1), "z2": round(npc.get("z_m",0),1), "end_t": t + 4.5})
                    elif nearest_op["operator"] == "无名":
                        nearest_op["sub_cd"] = 16.0
                        nearest_op["cast_pose"] = "point_drone"; nearest_op["cast_until"] = t + 2.2
                        pve_bonus = 45.0
                        world["skills"].append({"k": "nox_blade", "owner": nearest_op["id"], "x1": round(nearest_op["x"],1), "y1": round(nearest_op["y"],1), "z1": round(nearest_op.get("z_m",0),1), "x2": round(npc["x"],1), "y2": round(npc["y"],1), "z2": round(npc.get("z_m",0),1), "end_t": t + 3.8})
                ret_dmg = npc_rng.uniform(46.0, 68.0) * shield_mit + pve_bonus
                npc["hp"] -= ret_dmg
                nearest_op["firing_until"] = max(nearest_op["firing_until"], t + 1.6)
                world["tracers"].append({
                    "x1": round(nearest_op["x"], 1), "y1": round(nearest_op["y"], 1), "z1": round(nearest_op["z_m"], 1),
                    "x2": round(npc["x"], 1), "y2": round(npc["y"], 1), "z2": round(npc["z_m"], 1),
                    "c": nearest_op["color"]
                })
                if npc["hp"] <= 0:
                    npc["alive"] = False
                    npc["hp"] = 0.0
                    nearest_op["pve_kills"] = nearest_op.get("pve_kills", 0) + 1
                    log_ev("pve_kill", f"{nearest_op['display_name']}({nearest_op['operator']}) 清掉【{npc['fl']}·{npc['name']}】（枪声暴露位置）！", nearest_op["id"], 64)

        world["frames"].append({
            "npcs": [
                {
                    "id": n["id"],
                    "x": round(n["x"], 1),
                    "y": round(n["y"], 1),
                    "z": round(n["z_m"], 1),
                    "yaw": round(n["yaw"], 2),
                    "hp": round(n["hp"], 1),
                    "alive": n["alive"],
                    "firing": n["firing_until"] > t,
                }
                for n in world["npcs"]
            ],
            "t": round(t, 1),
            "jam": world["jammer_active"],
            "mandel": {"st": mb["state"], "x": round(mb["x"], 1), "y": round(mb["y"], 1), "prog": round(mb["decode_prog"], 1), "req": mb["decode_req"], "steals": mb["steal_count"]},
            "ext": {"drop_open": world["extracts"]["dropbag_open"], "drop_slots": world["extracts"]["dropbag_slots"], "sw_c": world["extracts"]["sw_centrifuge"], "sw_b": world["extracts"]["sw_blue"], "heli": round(world["extracts"]["heli_timer"], 1)},
            "asc": {"st": asc["state"], "tm": round(asc["timer"], 1)},
            "boss": {"alive": boss["alive"], "hp": round(boss["hp"], 1), "tanks": sum(1 for tk in boss["tanks"] if tk["alive"])},
            "tracers": world["tracers"],
            "skills": [{"k": sk["k"], "owner": sk.get("owner"), "x": sk.get("x"), "y": sk.get("y"), "z": sk.get("z",0), "x1": sk.get("x1"), "y1": sk.get("y1"), "z1": sk.get("z1",0), "x2": sk.get("x2"), "y2": sk.get("y2"), "z2": sk.get("z2",0), "targets": sk.get("targets",[]), "item": sk.get("item",""), "tier": sk.get("tier",0)} for sk in world["skills"]],
            "cements": [{"x": round(c["x"],1), "y": round(c["y"],1), "z": round(c.get("z",0),1), "yaw": round(c.get("yaw",0),2)} for c in world["cement_covers"]],
            "smokes": [{"x": round(s["x"], 1), "y": round(s["y"], 1), "z": round(s.get("z",0),1), "r": s["r"]} for s in world["smokes"]],
            "fires": [{"x": round(fz["x"], 1), "y": round(fz["y"], 1), "z": round(fz.get("z",0),1), "r": fz["r"]} for fz in world["fire_zones"]],
            "strikes": [{"x": round(y2["x"], 1), "y": round(y2["y"], 1), "z": round(y2.get("z",0),1), "rem": round(y2["hit_t"] - t, 1)} for y2 in world["yellow_strikes"]],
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
                    "pose": ("inspect_red" if (a.get("inspect_until", 0.0) > t and a["firing_until"] <= t) else (a["cast_pose"] if a["cast_until"] > t else "")),
                    "insp": a.get("inspect_item", "") if a.get("inspect_until", 0.0) > t else "",
                    "lean": a.get("lean_dir", 0) if a.get("lean_until", 0.0) > t else 0,
                    "crouch": (a.get("crouch_until", 0.0) > t and a["knockdown_until"] <= t),
                    "cc": "knockdown" if a["knockdown_until"] > t else ("blind" if a["blind_until"] > t else ("silence" if a["silence_until"] > t else ("bleed" if a["bleed_until"] > t else ""))),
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
                    "sitems": a["safebox_items"][:9],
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
        "npc_roster": [
            {"id": n["id"], "name": n["name"], "role": n["role"], "fl": n["fl"], "z": n["z_m"], "max_hp": n["max_hp"]}
            for n in world["npcs"]
        ],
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
                "red_pulls": a.get("red_pulls", 0),
                "armor_breaks": a.get("armor_breaks", 0),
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
