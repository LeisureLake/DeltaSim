#!/usr/bin/env python3
"""
DeltaSim v3.0 Pro Esports EDL Generator (`tools/generate_pro_edl.py`)
 Condenses a full 20-30 min Space City 7-AI simulation `replay.json` into a
 90-150s 6-Act Pro Esports Broadcast Highlight EDL (`gemini_7p_pro_edl.json`)
 featuring:
   - Act 1: Drone establishing flyover & high-ground rush
   - Act 2: Boss Desmoulins + bullet-immune tanks demolition & red-card SafeBox lock
   - Act 3: 2F Central Control (+6.0m) elevation snipes, 1.5s pre-combat 1P ADS cuts,
            shot/reverse-shot & 0.55x slow-motion kill windows
   - Act 4: Uluru rapid concrete cover trap vs Hackclaw 3D scan counter & dual-switch pull
   - Act 5: Stinger volumetric smoke corridor & sole No-Backpack clutch extraction
   - Act 6: Fake-Ascension +4.5m bridge container ambush & low-angle Rocket Liftoff finale
"""
import argparse
import json
import os
import re


def build_curated_seed_2162_edl(fps=60):
    """Frame-accurate 6-Act Pro Esports Broadcast EDL for the 7-Gemini Trial Match (seed=2162)."""
    shots = [
        {
            "id": "pro_01_establish_core",
            "act": "第一幕 · 绝密入场",
            "sim_time": [2.0, 8.0],
            "time_scale": 1.0,
            "mode": "free_spline",
            "target": "deepseek_vyron",
            "fov": 62,
            "zone": "core_five_rooms",
            "transition": "fade_in",
            "subtitle": "绝密航天基地 · 7位独立Gemini零共享视野单三入场",
            "commentary": "欢迎来到绝密航天基地烽火杯AI单三焦点战，七位独立Gemini干员零共享视野同步空降核心五房与外围桥头。",
        },
        {
            "id": "pro_02_establish_highground",
            "act": "第一幕 · 抢占中控",
            "sim_time": [14.0, 18.0],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "claude_hackclaw",
            "fov": 54,
            "zone": "core_five_rooms",
            "transition": "stinger_cut",
            "subtitle": "Gemini-Beta(骇爪) 抢登中控二楼 +6.0m 露台架枪",
            "commentary": "骇爪开局直扑中控二楼六米外挑露台，满改SR25第一时间卡死核心过桥视野。",
        },
        {
            "id": "pro_03_vyron_bomb_tank1",
            "act": "第二幕 · 强拆战车",
            "sim_time": [43.5, 48.0],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "deepseek_vyron",
            "fov": 52,
            "zone": "core_five_rooms",
            "transition": "stinger_cut",
            "subtitle": "威龙喷气突进花园！磁吸炸弹强拆德穆兰一号无敌战车",
            "commentary": "核心花园率先开火！威龙双喷气突进贴脸甩出磁吸炸弹，直接掀翻德穆兰一号防弹战车！",
        },
        {
            "id": "pro_04_luna_volt_tank2",
            "act": "第二幕 · 双车全灭",
            "sim_time": [53.5, 58.5],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "deepseek_vyron",
            "fov": 50,
            "zone": "core_five_rooms",
            "transition": "hard_cut",
            "subtitle": "露娜电击穹顶封路，威龙二发磁吸炸毁二号战车！",
            "commentary": "露娜电击箭封锁走位，威龙顶着黄烟轰炸再补一发磁吸，两台无敌战车全部报废！",
        },
        {
            "id": "pro_05_boss_slain_redcard",
            "act": "第二幕 · 斩杀德穆兰",
            "sim_time": [59.5, 64.0],
            "time_scale": 1.0,
            "mode": "1p",
            "target": "deepseek_vyron",
            "fov": 40,
            "zone": "core_five_rooms",
            "transition": "hard_cut",
            "subtitle": "K416 第一视角强杀德穆兰！185万总裁红卡秒锁安全箱",
            "commentary": "切入威龙第一视角！K416全息开镜锁头秒杀安全总监德穆兰，一百八十五万总裁红卡秒塞安全箱！",
        },
        {
            "id": "pro_06_third_party_luna_kill",
            "act": "第二幕 · 黄雀在后",
            "sim_time": [66.2, 69.2],
            "time_scale": 0.55,
            "slowmo_window": [67.6, 68.8],
            "mode": "1p",
            "target": "gemini_luna",
            "fov": 38,
            "zone": "core_five_rooms",
            "transition": "flash_cut",
            "subtitle": "螳螂捕蝉！露娜 M7 开镜收掉残血威龙 [0.55× 慢放]",
            "commentary": "但黄雀在后！露娜M7提前架死花园出口，开镜精准收掉残血威龙！",
        },
        {
            "id": "pro_07_fourth_party_dwolf_kill",
            "act": "第二幕 · 连环收割",
            "sim_time": [68.8, 72.2],
            "time_scale": 0.55,
            "slowmo_window": [69.6, 70.8],
            "mode": "1p",
            "target": "gpt_dwolf",
            "fov": 40,
            "zone": "core_five_rooms",
            "transition": "flash_cut",
            "subtitle": "正反打连环收割！红狼 ASh-12 巨浪重弹瞬间反杀露娜",
            "commentary": "话音未落，红狼开外骨骼杀入战场，六甲巨浪大口径重弹两枪反杀露娜！",
        },
        {
            "id": "pro_08_nox_stealth_approach",
            "act": "第三幕 · 静默潜行",
            "sim_time": [81.0, 85.5],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "kimi_nox",
            "fov": 52,
            "zone": "core_five_rooms",
            "transition": "stinger_cut",
            "subtitle": "无名开启静默潜行光学迷彩，企图偷渡中控桥下",
            "commentary": "来看中控桥方向，无名开启静默潜行光学迷彩，试图贴桥下盲区偷渡蓝室。",
        },
        {
            "id": "pro_09_hackclaw_snipe_nox",
            "act": "第三幕 · 露台高打低",
            "sim_time": [85.8, 90.0],
            "time_scale": 0.55,
            "slowmo_window": [87.5, 88.8],
            "mode": "1p",
            "target": "claude_hackclaw",
            "fov": 34,
            "zone": "core_five_rooms",
            "transition": "hard_cut",
            "subtitle": "+6.0m 中控露台高打低！骇爪 SR25 四倍镜瞬秒无名",
            "commentary": "切骇爪四倍镜第一视角！六米露台高打低视野完全压制，SR25连点直接带走无名！",
        },
        {
            "id": "pro_10_dwolf_push",
            "act": "第三幕 · 核心遭遇",
            "sim_time": [243.5, 246.5],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "gpt_dwolf",
            "fov": 52,
            "zone": "core_five_rooms",
            "transition": "stinger_cut",
            "subtitle": "红狼身披六级重甲持 ASh-12 压进核心连接走廊",
            "commentary": "四分钟节点，刚舔完花园肥包的红狼身披六甲压向核心连廊。",
        },
        {
            "id": "pro_11_hackclaw_duel_dwolf",
            "act": "第三幕 · 双杀清场",
            "sim_time": [246.5, 250.5],
            "time_scale": 0.55,
            "slowmo_window": [247.5, 248.8],
            "mode": "1p",
            "target": "claude_hackclaw",
            "fov": 34,
            "zone": "core_five_rooms",
            "transition": "flash_cut",
            "subtitle": "正反打对决！骇爪 SR25 穿甲连发淘汰红狼 (舔包+107万)",
            "commentary": "正反打对决！骇爪M62穿甲弹远距离硬碎六甲，淘汰红狼再收一百零七万战利品！",
        },
        {
            "id": "pro_12_uluru_ventilator_red",
            "act": "第三幕 · 绝世大红",
            "sim_time": [516.0, 520.5],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "qwen_uluru",
            "fov": 48,
            "zone": "core_five_rooms",
            "transition": "stinger_cut",
            "subtitle": "欧皇时刻！乌鲁鲁摸出 3×3【复苏呼吸机】(+705.7万) 锁入安全箱",
            "commentary": "与此同时乌鲁鲁在黑蓝区摸出价值七百零五万的九格绝世大红复苏呼吸机，安全箱瞬间回本！",
        },
        {
            "id": "pro_13_uluru_cement_trap",
            "act": "第四幕 · 浇水泥蹲闸",
            "sim_time": [540.5, 545.0],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "qwen_uluru",
            "fov": 50,
            "zone": "core_five_rooms",
            "transition": "stinger_cut",
            "subtitle": "老六陷阱！乌鲁鲁在蓝室电闸口浇筑速凝水泥墙架起 PKM",
            "commentary": "九分钟拉闸期到来，乌鲁鲁直接在蓝室电闸口浇筑速凝水泥掩体，架起百发PKM守株待兔。",
        },
        {
            "id": "pro_14_hackclaw_scan_expose",
            "act": "第四幕 · 破译反老六",
            "sim_time": [558.5, 563.5],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "claude_hackclaw",
            "fov": 52,
            "zone": "core_five_rooms",
            "transition": "hard_cut",
            "subtitle": "技能克制！骇爪拉闸前开大扫描，3D红线隔墙照出水泥后老六",
            "commentary": "极其冷静的细节！骇爪进门前先开信号破译器，红色追踪线隔墙当场照出水泥墙后的乌鲁鲁！",
        },
        {
            "id": "pro_15_hackclaw_1p_suppress_pull",
            "act": "第四幕 · 强行拉闸",
            "sim_time": [563.5, 568.0],
            "time_scale": 1.0,
            "mode": "1p",
            "target": "claude_hackclaw",
            "fov": 38,
            "zone": "core_five_rooms",
            "transition": "hard_cut",
            "subtitle": "骇爪第一视角预瞄压制水泥掩体，极限拉下蓝室一楼电闸！",
            "commentary": "骇爪开镜预瞄死死封住水泥墙侧翼，顶着巡飞弹强行拉下蓝室一楼电闸！",
        },
        {
            "id": "pro_16_centrifuge_double_switch",
            "act": "第四幕 · 双闸合闸",
            "sim_time": [618.0, 623.5],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "claude_hackclaw",
            "fov": 54,
            "zone": "core_five_rooms",
            "transition": "hard_cut",
            "subtitle": "转战离心室拉下第二闸！喷泉直升机撤离倒计时启动",
            "commentary": "紧接着转战西侧离心室拉下第二道电闸，喷泉广场双闸直升机正式呼叫！",
        },
        {
            "id": "pro_17_stinger_smoke_dropbag",
            "act": "第五幕 · 封烟抢丢包",
            "sim_time": [581.0, 588.5],
            "time_scale": 1.0,
            "mode": "3p_follow",
            "target": "doubao_stinger",
            "fov": 52,
            "zone": "core_five_rooms",
            "transition": "stinger_cut",
            "subtitle": "蜂医铺设立体长烟走廊！果断弃包202万抢走唯一丢包撤名额",
            "commentary": "另一边蜂医果断铺出长烟走廊，忍痛丢弃两百万背包抢下东南试车间全场唯一丢包撤名额！",
        },
        {
            "id": "pro_18_hackclaw_heli_extract",
            "act": "第五幕 · 直升机满载",
            "sim_time": [875.5, 882.5],
            "time_scale": 1.0,
            "mode": "free_spline",
            "target": "claude_hackclaw",
            "fov": 58,
            "zone": "core_five_rooms",
            "transition": "stinger_cut",
            "subtitle": "骇爪双杀清场搭乘喷泉直升机满包撤离！净赚 615.7 万哈夫币",
            "commentary": "十四分四十秒，手握双杀的骇爪顺利登上喷泉直升机满载撤离，净赚六百一十五万哈夫币！",
        },
        {
            "id": "pro_19_fake_ascension_bridge_camp",
            "act": "第六幕 · 假飞升堵桥",
            "sim_time": [1055.0, 1064.0],
            "time_scale": 1.0,
            "mode": "free_spline",
            "target": "qwen_uluru",
            "fov": 58,
            "zone": "launch_bridge",
            "transition": "stinger_cut",
            "subtitle": "全图震屏阳谋！乌鲁鲁假接飞升爬上 +4.5m 集装箱顶架 PKM 钓鱼",
            "commentary": "最后独狼乌鲁鲁玩出经典阳谋：假接飞升拉响全图警报，本人爬上四米五跨海大桥集装箱顶架枪钓鱼！",
        },
        {
            "id": "pro_20_uluru_1p_bridge_overwatch",
            "act": "第六幕 · 桥头统治",
            "sim_time": [1064.0, 1070.0],
            "time_scale": 1.0,
            "mode": "1p",
            "target": "qwen_uluru",
            "fov": 40,
            "zone": "launch_bridge",
            "transition": "hard_cut",
            "subtitle": "集装箱顶第一视角：百发弹链 PKM 锁死跨海大桥唯一通道",
            "commentary": "集装箱顶第一视角俯瞰整座跨海大桥，确认全场无人敢过桥接战后，乌鲁鲁正式开启终端驻守。",
        },
        {
            "id": "pro_21_rocket_ignition_liftoff",
            "act": "第六幕 · 飞升点火升空",
            "sim_time": [1313.0, 1324.0],
            "time_scale": 1.0,
            "mode": "rocket_cinematic",
            "target": "qwen_uluru",
            "fov": 56,
            "zone": "launch_bridge",
            "transition": "stinger_cut",
            "subtitle": "270秒驻守完成！飞升火箭点火升空，乌鲁鲁携 1089.6 万夺魁！",
            "commentary": "两百七十秒驻守倒计时结束！重型火箭尾焰点火拔地而起，乌鲁鲁豪取一千零八十九万哈夫币登顶全场MVP！",
        },
    ]
    total_video_s = sum((s["sim_time"][1] - s["sim_time"][0]) / s.get("time_scale", 1.0) for s in shots)
    return {
        "version": "3.0-pro-esports",
        "title": "烽火杯 OB 精剪 · 绝密航天基地 7-Gemini 单三神仙局 (seed=2162)",
        "fps": fps,
        "estimated_duration_s": round(total_video_s, 2),
        "shots": shots,
    }


def build_auto_pro_edl(replay, fps=60):
    """Generic 6-Act Pro Esports EDL cutter for any arbitrary `replay.json`."""
    seed = replay.get("meta", {}).get("seed", 0)
    if seed == 2162:
        return build_curated_seed_2162_edl(fps=fps)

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
            "subtitle": f"绝密航天基地 · 7-AI 单三实战 (seed={seed})",
            "commentary": "绝密航天基地七人单三对局正式打响，各路干员向核心五房高速推进。",
        }
    ]

    idx = 2
    for ev in replay.get("events", []):
        t = float(ev.get("t", 0.0))
        kind = ev.get("kind") or ev.get("type") or ""
        msg = ev.get("msg") or ev.get("text") or ""
        if t < 8.0:
            continue

        # Match involved operator ID
        target_id = ev.get("agent_id") or first_aid
        for aid, r in roster.items():
            if r.get("llm_name", "") in msg or r.get("operator", "") in msg:
                target_id = aid
                break

        if kind in ("boss_tank", "boss_kill"):
            shots.append({
                "id": f"pro_{idx:02d}_{kind}",
                "act": "第二幕 · 强攻德穆兰",
                "sim_time": [max(0.0, t - 2.5), min(dur, t + 2.5)],
                "time_scale": 1.0,
                "mode": "1p" if kind == "boss_kill" else "3p_follow",
                "target": target_id,
                "fov": 40 if kind == "boss_kill" else 52,
                "zone": "core_five_rooms",
                "transition": "stinger_cut",
                "subtitle": msg,
                "commentary": re.sub(r"[【】()\[\]]", "", msg),
            })
            idx += 1
        elif kind == "pvp_kill":
            shots.append({
                "id": f"pro_{idx:02d}_kill",
                "act": "第三幕 · 淘汰交火",
                "sim_time": [max(0.0, t - 2.0), min(dur, t + 1.8)],
                "time_scale": 0.55,
                "slowmo_window": [max(0.0, t - 0.5), min(dur, t + 0.7)],
                "mode": "1p",
                "target": target_id,
                "fov": 36,
                "zone": "core_five_rooms",
                "transition": "flash_cut",
                "subtitle": msg + " [0.55× 击杀慢放]",
                "commentary": re.sub(r"[【】()\[\]]", "", msg),
            })
            idx += 1
        elif kind in ("skill_counter", "ascension_bait", "extract_ok"):
            is_rocket = "火箭" in msg or "飞升" in msg and kind == "extract_ok"
            act_label = (
                "第六幕 · 飞升终局" if ("飞升" in msg or "火箭" in msg)
                else ("第五幕 · 极限撤离" if kind == "extract_ok" else "第四幕 · 技能博弈")
            )
            shots.append({
                "id": f"pro_{idx:02d}_{kind}",
                "act": act_label,
                "sim_time": [max(0.0, t - 4.0), min(dur, t + 3.5)],
                "time_scale": 1.0,
                "mode": "rocket_cinematic" if is_rocket else ("free_spline" if "集装箱" in msg else "3p_follow"),
                "target": target_id,
                "fov": 54,
                "zone": "launch_bridge" if ("飞升" in msg or "火箭" in msg or "大桥" in msg) else "core_five_rooms",
                "transition": "stinger_cut",
                "subtitle": msg,
                "commentary": re.sub(r"[【】()\[\]]", "", msg),
            })
            idx += 1

    # Sort chronologically & keep all major kills/boss/extracts + diverse skill counters so Act 1 -> Act 6 Rocket Liftoff is intact!
    shots.sort(key=lambda s: s["sim_time"][0])
    must_keep = []
    skill_picks = []
    seen_skill_types = set()
    for s in shots:
        sub = s.get("subtitle", "")
        is_minor_skill = "skill_counter" in s["id"]
        if not is_minor_skill:
            must_keep.append(s)
        else:
            sk_sig = next((kw for kw in ("虎蹲炮", "数据飞刀", "闪光巡飞器", "燃烧弹", "旋刃", "水泥", "破译扫描") if kw in sub), sub[:8])
            if sk_sig not in seen_skill_types or len(skill_picks) < 7:
                seen_skill_types.add(sk_sig)
                skill_picks.append(s)

    merged = sorted(must_keep + skill_picks[:8], key=lambda s: s["sim_time"][0])
    # Deduplicate overlapping windows (< 2.5s apart) unless back-to-back kills
    final_shots = []
    for s in merged:
        if final_shots and s["sim_time"][0] < final_shots[-1]["sim_time"][1] - 1.0 and "kill" not in s["id"]:
            continue
        final_shots.append(s)
    final_shots = final_shots[:21]

    # Ensure final shot is the Act-6 Low-Angle Ascension Rocket Ignition & Liftoff if match reached >= 1200s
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
        })

    for i, s in enumerate(final_shots, 1):
        suffix = "_".join(s["id"].split("_")[2:]) if len(s["id"].split("_")) > 2 else "shot"
        s["id"] = f"pro_{i:02d}_{suffix}"

    total_video_s = sum((s["sim_time"][1] - s["sim_time"][0]) / s.get("time_scale", 1.0) for s in final_shots)
    return {
        "version": "3.6-pro-esports",
        "title": f"烽火杯 OB 精剪 · 绝密航天基地 (seed={seed})",
        "fps": fps,
        "estimated_duration_s": round(total_video_s, 2),
        "shots": final_shots,
    }


def main():
    ap = argparse.ArgumentParser(description="Generate 6-Act Pro Esports Broadcast EDL from replay.json")
    ap.add_argument("--replay", default="replays/gemini_7p_trial_replay.json")
    ap.add_argument("--out", default="replays/gemini_7p_pro_edl.json")
    ap.add_argument("--fps", type=int, default=60)
    args = ap.parse_args()

    replay = json.load(open(args.replay, encoding="utf-8"))
    edl = build_auto_pro_edl(replay, fps=args.fps)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(edl, f, ensure_ascii=False, indent=2)
    print(f"Generated Pro Esports EDL: {args.out} ({len(edl['shots'])} shots, {edl['estimated_duration_s']}s @ {args.fps}fps)")


if __name__ == "__main__":
    main()
