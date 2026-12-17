#!/usr/bin/env python3
"""
DeltaSim v4.0 — Multi-LLM Space City Season Elo & Haff-Coin Arena Leaderboard Engine (`sim/arena_elo.py`)
=========================================================================================================
Tracks persistent 7-slot season standings (`data/arena_leaderboard.json`):
  - Pairwise 7-player Elo rating (`base=1500, K=22`) ranked by `(extracted, net_payout, kills)`
  - Extraction Rate %, Avg Net Haff-Coin Payout, Peak Single-Raid Payout, Total Kills, Deaths, K/D
  - Million-Haff Grade-6 Big-Red Pulls (`red_pulls`), Armor Shatters (`armor_breaks`), & Fake-Ascension Baits
"""
import json
import os
import time


def load_or_init_leaderboard(lb_path):
    if os.path.isfile(lb_path):
        try:
            return json.load(open(lb_path, encoding="utf-8"))
        except Exception:
            pass
    return {
        "version": "4.0",
        "season": "S1 · 绝密航天单三擂台赛",
        "total_matches": 0,
        "updated_at": "",
        "recent_matches": [],
        "players": {},
    }


def update_leaderboard_with_replay(lb_path, replay):
    lb = load_or_init_leaderboard(lb_path)
    roster = replay.get("roster", [])
    if not roster:
        return lb

    players = lb["players"]
    for r in roster:
        pid = r["id"]
        if pid not in players:
            players[pid] = {
                "id": pid,
                "llm_name": r.get("llm_name", pid),
                "operator": r.get("operator", ""),
                "color": r.get("color", "#38bdf8"),
                "weapon_name": r.get("weapon_name", ""),
                "strategy_title": r.get("strategy_title", ""),
                "elo": 1500.0,
                "matches": 0,
                "extracts": 0,
                "mvp_wins": 0,
                "kills": 0,
                "deaths": 0,
                "total_payout": 0,
                "max_payout": 0,
                "red_pulls": 0,
                "armor_breaks": 0,
                "ascension_baits": 0,
            }
        else:
            players[pid]["llm_name"] = r.get("llm_name", players[pid]["llm_name"])
            players[pid]["strategy_title"] = r.get("strategy_title", players[pid]["strategy_title"])

    # Sort raid placement by (net_payout + (500000 if extracted else 0) + kills * 180000)
    ranked = sorted(
        roster,
        key=lambda r: (r.get("net_payout", 0) + (450000 if r.get("extracted") else 0) + r.get("kills", 0) * 160000),
        reverse=True,
    )
    mvp_id = ranked[0]["id"]

    # Count fake-ascension baits from match events
    bait_owners = {
        ev.get("focus")
        for ev in replay.get("events", [])
        if ev.get("kind") == "ascension_bait" and ev.get("focus")
    }

    # Pairwise Elo update across all 7 participants (K_pair = 22 / 6)
    k_pair = 22.0 / max(1, len(ranked) - 1)
    elo_deltas = {r["id"]: 0.0 for r in ranked}
    for i in range(len(ranked)):
        pi = ranked[i]["id"]
        ei = players[pi]["elo"]
        for j in range(i + 1, len(ranked)):
            pj = ranked[j]["id"]
            ej = players[pj]["elo"]
            exp_i = 1.0 / (1.0 + 10.0 ** ((ej - ei) / 400.0))
            delta = k_pair * (1.0 - exp_i)
            elo_deltas[pi] += delta
            elo_deltas[pj] -= delta

    for r in ranked:
        pid = r["id"]
        p = players[pid]
        p["matches"] += 1
        p["elo"] = round(p["elo"] + elo_deltas[pid], 1)
        if r.get("extracted"):
            p["extracts"] += 1
        if pid == mvp_id:
            p["mvp_wins"] += 1
        p["kills"] += int(r.get("kills", 0))
        if not r.get("alive", True) and not r.get("extracted", False):
            p["deaths"] += 1
        pay = int(r.get("net_payout", 0))
        p["total_payout"] += pay
        if pay > p["max_payout"]:
            p["max_payout"] = pay
        p["red_pulls"] += int(r.get("red_pulls", 0))
        p["armor_breaks"] += int(r.get("armor_breaks", 0))
        if pid in bait_owners:
            p["ascension_baits"] += 1

    lb["total_matches"] = int(lb.get("total_matches", 0)) + 1
    lb["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    meta = replay.get("meta", {})
    lb["recent_matches"] = ([{
        "seed": meta.get("seed", 0),
        "provider": meta.get("provider", "playbook"),
        "duration_s": meta.get("duration_s", 0),
        "drama_score": meta.get("drama_score", 0),
        "mvp_id": mvp_id,
        "mvp_name": players[mvp_id]["llm_name"],
        "mvp_operator": players[mvp_id]["operator"],
        "mvp_payout": ranked[0].get("net_payout", 0),
        "extract_count": sum(1 for r in roster if r.get("extracted")),
    }] + lb.get("recent_matches", []))[:15]

    # Build sorted `standings` array for immediate UI consumption
    standings = []
    for p in players.values():
        m = max(1, p["matches"])
        standings.append({
            **p,
            "extract_rate": round(p["extracts"] * 100.0 / m, 1),
            "avg_payout": int(round(p["total_payout"] / m)),
            "kd": round(p["kills"] / max(1, p["deaths"]), 2),
        })
    standings.sort(key=lambda s: (s["elo"], s["avg_payout"]), reverse=True)
    lb["standings"] = standings

    os.makedirs(os.path.dirname(os.path.abspath(lb_path)), exist_ok=True)
    with open(lb_path, "w", encoding="utf-8") as f:
        json.dump(lb, f, ensure_ascii=False, indent=2)
    return lb
