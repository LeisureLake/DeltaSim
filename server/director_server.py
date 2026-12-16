#!/usr/bin/env python3
"""
Local Broadcast Director Gateway Server (default port 8095)
Serves `web/delta_space_city_director.html`, lists `replays/*.json`, and allows triggering
fresh headless matches (`playbook`, `gemini-cli`, `gemini-api`, or `openai`) locally.
"""
import argparse
import glob
import http.server
import json
import os
import subprocess
import urllib.parse

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SERVER_DIR)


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
            map_glb = "/models/map/space_city.glb" if os.path.isfile(os.path.join(ROOT_DIR, "models", "map", "space_city.glb")) else None
            self._send_json({"operators": ops, "map": map_glb})
            return
        if parsed.path == "/api/replays":
            files = sorted(glob.glob(os.path.join(ROOT_DIR, "replays", "*_replay.json")), key=os.path.getmtime, reverse=True)
            items = [{"name": os.path.basename(f), "path": "/replays/" + os.path.basename(f), "size": os.path.getsize(f)} for f in files]
            self._send_json({"replays": items})
            return
        if parsed.path == "/api/run":
            qs = urllib.parse.parse_qs(parsed.query)
            provider = qs.get("provider", ["playbook"])[0]
            seed = int(qs.get("seed", ["2026"])[0])
            prefix = f"live_{provider}_{seed}"
            subprocess.run(["python3", os.path.join(ROOT_DIR, "sim", "engine.py"), "--seed", str(seed), "--provider", provider, "--out-prefix", prefix], check=False)
            self._send_json({"status": "ok", "replay_path": f"/replays/{prefix}_replay.json", "edl_path": f"/replays/{prefix}_edl.json"})
            return
        return super().do_GET()

    def _send_json(self, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8095)
    args = ap.parse_args()
    print(f"DeltaSim Director Server listening on {args.host}:{args.port} (/director/)")
    http.server.ThreadingHTTPServer((args.host, args.port), DirectorHandler).serve_forever()
