"""
7-LLM Tactical Decision Brain for Delta Force: Space City (航天基地 7 AI 单三斗蛐蛐)
Supports both live OpenAI-compatible / DeepSeek / Claude / Gemini HTTP APIs and a deterministic
Game-Theory Utility Brain fallback, strictly enforcing the Haavk Core Signal Jamming blind spot.
"""
import json
import math
import os
import random
import urllib.request


SYSTEM_PROMPT = """你正在参加《三角洲行动》绝密航天基地单人单三（7人自由混战）搜打撤对局。
你的唯一终极目标：尽可能活着带出最高价值的哈夫币物资（或成功破译曼德尔砖）。一旦阵亡，除 3x3 安全箱外的胸挂和背包战利品将全部掉落归零！
请根据输入的态势 JSON（注意：处于核心信号屏蔽区时你将失去小地图与外部撤离动态），返回一个 JSON 对象：
{"action": "<动作枚举>", "target_landmark": "<目标地标ID>", "monologue": "<28字以内第一人称真实玩家内心独白>"}"""


def build_observation(agent, world):
    """Enforces Haavk Core Signal Jamming blind-spot rules on AI observations."""
    jam_active = world["jammer_active"]
    z = world["data"]["core_jam_zone"]
    in_jam_zone = jam_active and (z["x1"] <= agent["x"] <= z["x2"] and z["y1"] <= agent["y"] <= z["y2"])

    obs = {
        "time_s": round(world["time"], 1),
        "self": {
            "operator": agent["operator"],
            "hp": round(agent["hp"], 1),
            "armor_durability": round(agent["armor_dur"], 1),
            "safebox_value": agent["safebox_val"],
            "rig_value": agent["rig_val"],
            "bag_value": agent["bag_val"],
            "has_explosive_skill": agent["explosive_skill"],
            "carrying_mandel": world["mandel"]["carrier_id"] == agent["id"],
            "signal_jammed": in_jam_zone,
        },
        "visible_threats": agent.get("visible_enemies", []),
        "sound_clues": agent.get("recent_sounds", []),
    }

    if in_jam_zone:
        obs["intel_warning"] = "警告：处于哈夫克核心信号屏蔽区！无法获取精确罗盘坐标、外部拉闸进度与丢包撤剩余名额，仅可凭枪声与视线判断。"
    else:
        obs["gps"] = {"x": round(agent["x"], 1), "y": round(agent["y"], 1), "near_poi": agent["near_poi"]}
        obs["global_status"] = {
            "mandel_state": world["mandel"]["state"],
            "mandel_red_diamond_xy": world["mandel"].get("public_xy"),
            "dropbag_open": world["extracts"]["dropbag_open"],
            "dropbag_slots_left": world["extracts"]["dropbag_slots"],
            "switch_centrifuge_pulled": world["extracts"]["sw_centrifuge"],
            "switch_blue_pulled": world["extracts"]["sw_blue"],
            "heli_countdown_s": world["extracts"]["heli_timer"],
            "ascension_state": world["ascension"]["state"],
        }
    return obs


def decide_utility(agent, world, rng):
    """High-personality game-theoretic decision maker tailored to Space City rules."""
    obs = build_observation(agent, world)
    w = agent["style_weights"]
    t = world["time"]
    total_floating = agent["rig_val"] + agent["bag_val"]
    in_jam = obs["self"]["signal_jammed"]
    mandel = world["mandel"]
    asc = world["ascension"]
    ext = world["extracts"]

    # 1. Carrying MandelBrick -> rush nearest decode station!
    if mandel["carrier_id"] == agent["id"]:
        st = min(["mandel_decode_1", "mandel_decode_2", "mandel_decode_3"],
                 key=lambda k: math.hypot(world["landmarks"][k]["x"] - agent["x"], world["landmarks"][k]["y"] - agent["y"]))
        return {
            "action": "deliver_mandel",
            "target_landmark": st,
            "monologue": "红菱全图亮了！趁那帮老六没合围赶紧冲破译站！"
        }

    # 2. Rocket cabin open -> grab golden loot / extract!
    if asc["state"] in ("cabin_loot", "launch_countdown"):
        dist_r = math.hypot(world["landmarks"]["extract_rocket"]["x"] - agent["x"], world["landmarks"]["extract_rocket"]["y"] - agent["y"])
        if dist_r < 420 or total_floating > 450000:
            return {
                "action": "board_rocket",
                "target_landmark": "extract_rocket",
                "monologue": "火箭舱开了！封烟往飞升台冲，蹭上这班火箭直接暴富！"
            }

    # 3. Wealthy & Drop-bag 1-slot extract open (and mostly rig/safebox or desperate low HP)
    if ext["dropbag_open"] and ext["dropbag_slots"] > 0:
        if (agent["hp"] < 55 and total_floating > 180000) or (agent["rig_val"] > 300000 and agent["bag_val"] < 250000 and w["aggro"] < 0.65):
            return {
                "action": "rush_dropbag",
                "target_landmark": "extract_dropbag",
                "monologue": "绝密试车间就1个丢包名额，先把胸挂里的货带出去再说！"
            }

    # 4. Helicopter dual-switch extract active
    if ext["heli_timer"] > 15 and (total_floating > 600000 or t > 1100):
        return {
            "action": "extract_heli",
            "target_landmark": "extract_heli",
            "monologue": "双闸开了！先去桥下货车后面蹲最后十秒混烟撤离！"
        }

    # 5. Ascension available at 920s+: either fake-ascension bridge camp OR real terminal defense!
    if asc["state"] == "available" and t >= 920:
        if w["bridge_camp"] >= 0.75:
            return {
                "action": "fake_ascension_camp",
                "target_landmark": "ascension_take",
                "monologue": "嘿嘿，接个飞升不开电脑，转身爬集装箱堵桥钓鱼！"
            }
        if w["aggro"] >= 0.68 and agent["hp"] > 65:
            return {
                "action": "start_ascension",
                "target_landmark": "ascension_take",
                "monologue": "直接接飞升破译终端！留几个台下人机给我当警报器！"
            }

    # 6. Someone else triggered Ascension -> Bridge ambush or hijack!
    if asc["state"] in ("taken_bait", "defending") and asc["owner_id"] != agent["id"]:
        if w["bridge_camp"] > 0.60 or w["aggro"] > 0.72:
            tgt = "bridge_camp" if asc["state"] == "taken_bait" else "ascension_terminal"
            return {
                "action": "hijack_ascension",
                "target_landmark": tgt,
                "monologue": "全图震动有人开飞升！身上肯定有大红，去大桥截胡他！"
            }

    # 7. MandelBrick unlocked or decoding -> contest it!
    if mandel["state"] in ("spawned", "dropped") and t >= 120 and w["greed"] > 0.75:
        return {
            "action": "grab_mandel",
            "target_landmark": mandel["landmark_id"],
            "monologue": "曼德尔砖刷新解锁了，富贵险中求，摸到砖守四分钟稳赚！"
        }
    if mandel["state"] == "decoding" and mandel["decoder_id"] != agent["id"] and w["aggro"] > 0.58:
        return {
            "action": "steal_mandel",
            "target_landmark": mandel["station_id"],
            "monologue": "有人在破译站读条！等他状态残了摸过去抢砖还能减30秒！"
        }

    # 8. Boss Desmoulins alive & operator has explosive skills!
    if world["boss"]["alive"] and agent["explosive_skill"] and w["boss_hunt"] > 0.72 and t > 90 and agent["hp"] > 75:
        return {
            "action": "hunt_boss",
            "target_landmark": "poi_garden",
            "monologue": f"我有{agent['skill_name'].split('+')[0].strip()}能炸老太的无敌战车，收了她的五级甲和M700！"
        }

    # 9. Inside jammed core & wants intel restored / bounty
    if in_jam and world["jammer_active"] and rng.random() < 0.28:
        return {
            "action": "sabotage_jammer",
            "target_landmark": "poi_jammer",
            "monologue": "核心区小地图全是雪花太吃亏了，顺手把哈夫克屏蔽器砸了拿赏金！"
        }

    # 10. Need extraction -> pull switches if heavy bag!
    if total_floating > 850000 or t > 820:
        if not ext["sw_centrifuge"]:
            return {
                "action": "pull_switch_c",
                "target_landmark": "switch_centrifuge",
                "monologue": "包里大红塞不下安全箱不能走丢包，先去离心一楼拉第一个闸！"
            }
        if not ext["sw_blue"]:
            return {
                "action": "pull_switch_b",
                "target_landmark": "switch_blue",
                "monologue": "离心闸拉了，再去蓝室一楼看眼二楼老六把双闸合上！"
            }

    # 11. Default looting rotation (Core 5 rooms for chads, outer/stealth for rats)
    core_rooms = ["poi_ceo", "poi_centrifuge", "poi_blue", "poi_buoyancy", "poi_black"]
    outer_rooms = ["poi_ctrl_in", "poi_east_bridge", "spawn_dorm", "extract_dropbag"]
    if w["aggro"] > 0.60 or (not world["boss"]["alive"]):
        tgt = rng.choice(core_rooms)
        line = "直奔核心五房摸保险箱，看能不能出一颗1314万的非洲之心！"
    else:
        tgt = rng.choice(outer_rooms + ["poi_buoyancy", "poi_centrifuge"])
        line = "花园老太的M700太吓人，我没爆炸技能拆战车，先贴边偷吃一波！"
    return {"action": "loot_poi", "target_landmark": tgt, "monologue": line}
