#!/usr/bin/env python3
"""
DeltaSim v4.0 Pro Esports 16:9 EDL Generator (`tools/generate_pro_edl.py`)
==========================================================================
Condenses a full 20-30 min Space City 7-AI simulation `replay.json` into a
90-155s 6-Act 16:9 Pro Esports Broadcast Highlight EDL (`gemini_7p_pro_edl.json`):
  - Auto-cuts `1p` Dual-Hand Big-Red Inspect Closeup Shots (`red_loot`: 非洲之心 / 复苏呼吸机 / 总裁红卡)
  - Auto-cuts `1p` 0.55x Slow-Mo Kill & Armor-Break (`armor_break`) / 3D High-Ground Snipe highlights
  - Embeds `radio_speaker` + `radio_line` per shot from live AI operator `monologue` frames so
    `tools/post_edit_pro.py` synthesizes 7-voice Walkie-Talkie Tactical Comms alongside Shoutcaster VO!
"""
import argparse
import json
import os
import re


def _lookup_agent_monologue(replay, agent_id, sim_t):
    best_line = ""
    best_dt = 1e9
    for fr in replay.get("frames", []):
        dt = abs(float(fr.get("t", 0.0)) - sim_t)
        if dt <= 6.0:
            for ag in fr.get("agents", []):
                if ag.get("id") == agent_id and ag.get("line"):
                    if dt < best_dt:
                        best_dt = dt
                        best_line = ag["line"]
    return best_line


def build_auto_pro_edl(replay, fps=60):
    seed = replay.get("meta", {}).get("seed", 0)
    roster = {r["id"]: r for r in replay.get("roster", [])}
    first_aid = replay["roster"][0]["id"] if replay.get("roster") else "deepseek_vyron"
    dur = float(replay.get("meta", {}).get("duration_s", 600.0))

    shots = [
        {
            "id": "pro_01_establish",
            "act": "第一幕 · 绝密入场",
            "sim_time": [1.0, min(8.0, dur)],
            "time_scale": 1.0,
            "mode": "free_spline",
            "target": first_aid,
            "fov": 62,
            "zone": "core_five_rooms",
            "transition": "fade_in",
            "subtitle": f"绝密航天基地 · 7-AI 零共享视野单三入场 (seed={seed})",
            "commentary": "欢迎来到绝密航天基地烽火杯单三焦点战，七位大模型干员零共享视野同步空降核心五房与外围桥头。",
            "radio_speaker": first_aid,
            "radio_line": _lookup_agent_monologue(replay, first_aid, 2.0),
        }
    ]

    idx = 2
    red_inspect_count = 0
    for ev in replay.get("events", []):
        t = float(ev.get("t", 0.0))
        kind = ev.get("kind") or ev.get("type") or ""
        msg = ev.get("msg") or ev.get("text") or ""
        if t < 6.0:
            continue

        target_id = ev.get("focus") or ev.get("agent_id") or first_aid
        for aid, r in roster.items():
            if r.get("llm_name", "") in msg or r.get("operator", "") in msg:
                target_id = aid
                break

        if kind == "red_loot" and red_inspect_count < 3:
            red_inspect_count += 1
            shots.append({
                "id": f"pro_{idx:02d}_red_inspect",
                "act": "欧皇检视 · 绝世大红",
                "sim_time": [round(max(0.0, t - 0.3), 1), round(min(dur, t + 3.4), 1)],
                "time_scale": 0.85,
                "mode": "1p",
                "target": target_id,
                "fov": 42,
                "zone": "core_five_rooms",
                "transition": "stinger_cut",
                "subtitle": "✨ 1P双手检视大红 · " + msg,
                "commentary": re.sub(r"[【】()\[\]+·]", "", msg),
                "radio_speaker": target_id,
                "radio_line": _lookup_agent_monologue(replay, target_id, t + 0.5),
            })
            idx += 1
        elif kind in ("boss_tank", "boss_kill"):
            shots.append({
                "id": f"pro_{idx:02d}_{kind}",
                "act": "第二幕 · 强攻德穆兰",
                "sim_time": [round(max(0.0, t - 2.4), 1), round(min(dur, t + 2.6), 1)],
                "time_scale": 1.0,
                "mode": "1p" if kind == "boss_kill" else "3p_follow",
                "target": target_id,
                "fov": 40 if kind == "boss_kill" else 52,
                "zone": "core_five_rooms",
                "transition": "stinger_cut",
                "subtitle": msg,
                "commentary": re.sub(r"[【】()\[\]]", "", msg),
                "radio_speaker": target_id,
                "radio_line": _lookup_agent_monologue(replay, target_id, t),
            })
            idx += 1
        elif kind == "pvp_kill":
            shots.append({
                "id": f"pro_{idx:02d}_kill",
                "act": "第三幕 · 破甲淘汰",
                "sim_time": [round(max(0.0, t - 2.1), 1), round(min(dur, t + 1.8), 1)],
                "time_scale": 0.55,
                "slowmo_window": [round(max(0.0, t - 0.5), 1), round(min(dur, t + 0.7), 1)],
                "mode": "1p",
                "target": target_id,
                "fov": 36,
                "zone": "core_five_rooms",
                "transition": "flash_cut",
                "subtitle": msg + " [0.55× 慢放]",
                "commentary": re.sub(r"[【】()\[\]+]", "", msg),
                "radio_speaker": target_id,
                "radio_line": _lookup_agent_monologue(replay, target_id, t + 0.5),
            })
            idx += 1
        elif kind in ("skill_counter", "armor_break", "ascension_bait", "extract_ok"):
            is_rocket = ("火箭" in msg or "飞升" in msg) and kind == "extract_ok"
            act_label = (
                "第六幕 · 飞升终局" if ("飞升" in msg or "火箭" in msg)
                else ("第五幕 · 极限撤离" if kind == "extract_ok" else ("第三幕 · 爆甲压制" if kind == "armor_break" else "第四幕 · 技能博弈"))
            )
            shots.append({
                "id": f"pro_{idx:02d}_{kind}",
                "act": act_label,
                "sim_time": [round(max(0.0, t - 3.2), 1), round(min(dur, t + 3.2), 1)],
                "time_scale": 1.0,
                "mode": "rocket_cinematic" if is_rocket else ("free_spline" if "集装箱" in msg else "3p_follow"),
                "target": target_id,
                "fov": 54,
                "zone": "launch_bridge" if ("飞升" in msg or "火箭" in msg or "大桥" in msg) else "core_five_rooms",
                "transition": "stinger_cut",
                "subtitle": msg,
                "commentary": re.sub(r"[【】()\[\]💥]", "", msg),
                "radio_speaker": target_id,
                "radio_line": _lookup_agent_monologue(replay, target_id, t),
            })
            idx += 1

    shots.sort(key=lambda s: s["sim_time"][0])
    must_keep = []
    skill_picks = []
    seen_sigs = set()
    for s in shots:
        sub = s.get("subtitle", "")
        is_opt = ("skill_counter" in s["id"]) or ("armor_break" in s["id"])
        if not is_opt:
            must_keep.append(s)
        else:
            sig = next((kw for kw in ("虎蹲炮", "数据飞刀", "闪光巡飞器", "燃烧弹", "旋刃", "水泥", "破译扫描", "碎甲") if kw in sub), sub[:8])
            if sig not in seen_sigs or len(skill_picks) < 7:
                seen_sigs.add(sig)
                skill_picks.append(s)

    merged = sorted(must_keep + skill_picks[:8], key=lambda s: s["sim_time"][0])
    final_shots = []
    for s in merged:
        if final_shots and s["sim_time"][0] < final_shots[-1]["sim_time"][1] - 0.8 and ("kill" not in s["id"]) and ("red_inspect" not in s["id"]):
            continue
        final_shots.append(s)
    final_shots = final_shots[:22]

    if dur >= 1200.0 and (not final_shots or final_shots[-1].get("mode") != "rocket_cinematic"):
        rk_owner = next((r["id"] for r in replay.get("roster", []) if "火箭" in (r.get("extract_way") or "")), "qwen_uluru")
        final_shots.append({
            "id": "pro_finale_rocket",
            "act": "第六幕 · 飞升点火升空",
            "sim_time": [round(max(0.0, dur - 11.5), 1), round(dur, 1)],
            "time_scale": 1.0,
            "mode": "rocket_cinematic",
            "target": rk_owner,
            "fov": 58,
            "zone": "launch_bridge",
            "transition": "stinger_cut",
            "subtitle": "飞升者火箭点火升空！烈焰尾流拔地而起圆满收官",
            "commentary": "倒计时归零，飞升者运载火箭四助推器同时点火拔地而起，绝密航天千万哈夫币圆满带出！",
            "radio_speaker": rk_owner,
            "radio_line": _lookup_agent_monologue(replay, rk_owner, dur - 4.0),
        })

    for i, s in enumerate(final_shots, 1):
        suffix = "_".join(s["id"].split("_")[2:]) if len(s["id"].split("_")) > 2 else "shot"
        s["id"] = f"pro_{i:02d}_{suffix}"

    total_video_s = sum((s["sim_time"][1] - s["sim_time"][0]) / s.get("time_scale", 1.0) for s in final_shots)
    return {
        "version": "4.0-pro-esports-16x9",
        "aspect_ratio": "16:9",
        "resolution": [1920, 1080],
        "title": f"烽火杯 16:9 OB 精剪 · 绝密航天基地 (seed={seed})",
        "fps": fps,
        "estimated_duration_s": round(total_video_s, 2),
        "shots": final_shots,
    }


def main():
    ap = argparse.ArgumentParser(description="Generate 16:9 6-Act Pro Esports Broadcast EDL from replay.json")
    ap.add_argument("--replay", default="replays/gemini_7p_trial_replay.json")
    ap.add_argument("--out", default="replays/gemini_7p_pro_edl.json")
    ap.add_argument("--fps", type=int, default=60)
    args = ap.parse_args()

    replay = json.load(open(args.replay, encoding="utf-8"))
    edl = build_auto_pro_edl(replay, fps=args.fps)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(edl, f, ensure_ascii=False, indent=2)
    print(f"Generated 16:9 Pro Esports EDL: {args.out} ({len(edl['shots'])} shots, {edl['estimated_duration_s']}s @ {args.fps}fps)")


if __name__ == "__main__":
    main()
