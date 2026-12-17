#!/usr/bin/env python3
"""
DeltaSim v4.0 — Local Broadcast Director & Multi-LLM Season Arena Gateway (`server/director_server.py`)
======================================================================================================
Serves `web/delta_space_city_director.html` (default port 8095) and provides a one-click live API pipeline:
  - `GET /api/models`: Auto-discovers `.glb` operator skins & `space_city.glb` in `models/`
  - `GET /api/replays`: Lists all available `*_replay.json` + matching `*_pro_edl.json`
  - `GET /api/leaderboard`: Returns persistent 7-LLM Season Elo & Haff-Coin Arena standings (`data/arena_leaderboard.json`)
  - `GET /api/run?provider=playbook|gemini-cli|gemini-api|openai|utility&seed=2026`:
      1. Runs `sim/engine.py` (True 3D LOS, Big-Red 1P Inspect, Armor Break, Q/E Lean Peek & Full Sub-Skill Suite)
      2. Chains `tools/solve_real_grounding.py --skip-nav-bake` (~1.5s real 3D floor grounding & capsule wall depenetration)
      3. Chains `tools/generate_pro_edl.py` (16:9 6-Act Pro Highlight EDL with 1P Red-Loot Inspect & Radio Monologues)
      4. Updates `data/arena_leaderboard.json` via `sim/arena_elo.py` and returns ready-to-play replay + pro EDL + standings!
"""
import argparse
import glob
import http.server
import json
import os
import subprocess
import sys
import urllib.parse

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SERVER_DIR)
sys.path.insert(0, os.path.join(ROOT_DIR, "sim"))
from arena_elo import load_or_init_leaderboard, update_leaderboard_with_replay


class DirectorHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT_DIR, **kwargs)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/director", "/director/"):
            self.path = "/web/delta_space_city_director.html"
            return super().do_GET()

        if parsed.path == "/api/models":
            op_dir = os.path.join(ROOT_DIR, "models", "operators")
            ops = {}
            if os.path.isdir(op_dir):
                for fn in os.listdir(op_dir):
                    if fn.endswith(".glb"):
                        ops[fn[:-4]] = "/models/operators/" + fn
            map_glb = None
            for cand in ("models/map/space_city.glb", "models/space_city_real_proxy.glb"):
                if os.path.isfile(os.path.join(ROOT_DIR, cand)):
                    map_glb = "/" + cand
                    break
            self._send_json({"operators": ops, "map": map_glb})
            return

        if parsed.path == "/api/replays":
            files = sorted(glob.glob(os.path.join(ROOT_DIR, "replays", "*_replay.json")), key=os.path.getmtime, reverse=True)
            items = []
            for f in files:
                bn = os.path.basename(f)
                pro_cand = bn.replace("_replay.json", "_pro_edl.json")
                edl_cand = bn.replace("_replay.json", "_edl.json")
                items.append({
                    "name": bn,
                    "path": "/replays/" + bn,
                    "pro_edl_path": ("/replays/" + pro_cand) if os.path.isfile(os.path.join(ROOT_DIR, "replays", pro_cand)) else ("/replays/" + edl_cand),
                    "size": os.path.getsize(f),
                })
            self._send_json({"replays": items})
            return

        if parsed.path == "/api/leaderboard":
            lb_path = os.path.join(ROOT_DIR, "data", "arena_leaderboard.json")
            self._send_json(load_or_init_leaderboard(lb_path))
            return

        if parsed.path == "/api/run":
            qs = urllib.parse.parse_qs(parsed.query)
            provider = qs.get("provider", ["playbook"])[0]
            seed = int(qs.get("seed", ["2026"])[0])
            prefix = f"live_{provider}_{seed}"
            rep_fs = os.path.join(ROOT_DIR, "replays", f"{prefix}_replay.json")
            edl_fs = os.path.join(ROOT_DIR, "replays", f"{prefix}_edl.json")
            pro_edl_fs = os.path.join(ROOT_DIR, "replays", f"{prefix}_pro_edl.json")
            py_bin = sys.executable or "python3"

            # Step 1: Headless 7-AI Match Simulation
            subprocess.run(
                [py_bin, os.path.join(ROOT_DIR, "sim", "engine.py"), "--seed", str(seed), "--provider", provider, "--out-prefix", prefix],
                cwd=ROOT_DIR, check=False,
            )

            # Step 2: Fast ~1.5s v4.0 Real-3D Terrain Grounding & Capsule Wall Depenetration
            glb_fs = os.path.join(ROOT_DIR, "models", "space_city_real_proxy.glb")
            if os.path.isfile(rep_fs) and os.path.isfile(glb_fs):
                subprocess.run(
                    [
                        py_bin, os.path.join(ROOT_DIR, "tools", "solve_real_grounding.py"),
                        "--glb", glb_fs,
                        "--map-data", os.path.join(ROOT_DIR, "data", "space_city_map_data.json"),
                        "--elev", os.path.join(ROOT_DIR, "data", "space_city_real_elevation.json"),
                        "--replay", rep_fs,
                        "--out-web-gz", "",
                        "--skip-nav-bake",
                    ],
                    cwd=ROOT_DIR, check=False,
                )

            # Step 3: 16:9 6-Act Pro Highlight EDL Generation (with 1P Red-Loot Inspect & Radio Comms)
            if os.path.isfile(rep_fs):
                subprocess.run(
                    [py_bin, os.path.join(ROOT_DIR, "tools", "generate_pro_edl.py"), "--replay", rep_fs, "--out", pro_edl_fs],
                    cwd=ROOT_DIR, check=False,
                )

            # Step 4: Persistent Season Elo & Haff-Coin Arena Leaderboard Update
            lb_path = os.path.join(ROOT_DIR, "data", "arena_leaderboard.json")
            lb = load_or_init_leaderboard(lb_path)
            if os.path.isfile(rep_fs):
                try:
                    rep_obj = json.load(open(rep_fs, encoding="utf-8"))
                    lb = update_leaderboard_with_replay(lb_path, rep_obj)
                except Exception:
                    pass

            self._send_json({
                "status": "ok",
                "seed": seed,
                "provider": provider,
                "replay_path": f"/replays/{prefix}_replay.json",
                "edl_path": f"/replays/{prefix}_edl.json",
                "pro_edl_path": f"/replays/{prefix}_pro_edl.json" if os.path.isfile(pro_edl_fs) else f"/replays/{prefix}_edl.json",
                "leaderboard": lb,
            })
            return

        return super().do_GET()

    def _send_json(self, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8095)
    args = ap.parse_args()
    print(f"DeltaSim v4.0 Director & Season Arena Server listening on http://{args.host}:{args.port}/director/")
    http.server.ThreadingHTTPServer((args.host, args.port), DirectorHandler).serve_forever()
