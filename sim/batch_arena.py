#!/usr/bin/env python3
"""
Batch Arena & "神仙局" Drama Scorer for DeltaSim Space City
Runs multiple seeds with the 7-Gemini Playbook (or live API), ranks every match by Drama Index
(Garden 3-way Boss clash, Hackclaw decoder counter-ambush, Stinger 1-slot drop-bag heist, Uluru fake-Ascension bridge bait),
and saves the top highlight match to `replays/gemini_7p_trial_replay.json` & `replays/gemini_7p_trial_edl.json`.
"""
import argparse
import json
import os
import sys

SIM_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SIM_DIR)
sys.path.insert(0, SIM_DIR)
from engine import run_match


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=12)
    ap.add_argument("--base-seed", type=int, default=2026)
    ap.add_argument("--playbook", default=os.path.join(ROOT_DIR, "data", "gemini_7p_decisions.json"))
    args = ap.parse_args()

    best_rep, best_edl = None, None
    best_score = -1

    for i in range(args.runs):
        sd = args.base_seed + i * 17
        rep, edl = run_match(seed=sd, provider="playbook", playbook_path=args.playbook)
        # Bonus drama score when multiple signature mechanics all trigger in the same raid!
        kinds = {e["kind"] for e in rep["events"]}
        combo_bonus = 0
        if "boss_kill" in kinds:
            combo_bonus += 35
        if "skill_counter" in kinds:
            combo_bonus += 30
        if any("丢包撤" in e["text"] for e in rep["events"]):
            combo_bonus += 40
        if any("假接飞升" in e["text"] or "飞升" in e["text"] for e in rep["events"]):
            combo_bonus += 45
        ext_cnt = sum(1 for r in rep["roster"] if r["extracted"])
        if 2 <= ext_cnt <= 4:
            combo_bonus += 30

        score = rep["meta"]["drama_score"] + combo_bonus
        rep["meta"]["drama_score"] = score
        print(f"  [Run {i+1:02d} | seed={sd}] duration={rep['meta']['duration_s']:6.1f}s | extracts={ext_cnt} | shots={edl['total_shots']:2d} | drama_score={score}")
        if score > best_score:
            best_score = score
            best_rep, best_edl = rep, edl

    rep_out = os.path.join(ROOT_DIR, "replays", "gemini_7p_trial_replay.json")
    edl_out = os.path.join(ROOT_DIR, "replays", "gemini_7p_trial_edl.json")
    json.dump(best_rep, open(rep_out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(best_edl, open(edl_out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    print(f"\n★ 已选出最佳神仙局 (seed={best_rep['meta']['seed']}, 戏剧分={best_score}) -> replays/gemini_7p_trial_replay.json")
    print("--- 终局结算排行榜 ---")
    for idx, r in enumerate(sorted(best_rep["roster"], key=lambda x: x["net_payout"], reverse=True), 1):
        st = r["extract_way"] if r["extracted"] else ("存活" if r["alive"] else "阵亡(仅保底安全箱)")
        print(f"  #{idx} {r['llm_name']:14s} ({r['operator']} · {r['weapon_name']:6s}) | 战术: {r['strategy_title']} | 击杀={r['kills']} | {st:14s} | 净带出={r['net_payout']:,} | 安全箱={r['safebox_items']}")
    print("\n--- 关键高光时间线 ---")
    for ev in reversed(best_rep["events"]):
        if ev["score"] >= 80:
            m, s = divmod(int(ev["t"]), 60)
            print(f"  [{m:02d}:{s:02d}] ({ev['kind']}) {ev['text']}")


if __name__ == "__main__":
    main()
