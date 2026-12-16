#!/usr/bin/env python3
"""
DeltaSim v3.0 — Pro Esports FFmpeg Audio/Visual Post-Production Pipeline (`tools/post_edit_pro.py`)

Turns Blender rendered shot sequences (`renders/<shot_id>_####.png` or `renders/<shot_id>.mp4`)
or a Web Director recording into a finished 1920x1080 60fps Pro Esports Broadcast Highlight MP4:
  1. Play-by-Play Commentary TTS: Auto-detects `edge-tts`, Windows SAPI (`System.Speech`), or macOS `say`
     to voice each shot's `commentary` line (gracefully falls back to instrumental + SFX if offline).
  2. Zero-Dependency Procedural Audio Engine (44.1kHz Stereo WAV):
     - Tactical 132-BPM Electronic Drum & Sub-Bass BGM (auto-intensifies on combat & rocket liftoff acts)
     - Frame-synced Rifle Gunfire bursts, Magnetic Bomb explosions, Hackclaw Sonar Scan pulses,
       Esports Hitmarker + Kill Confirm Chimes on `slowmo_window` kills, Rocket Booster roar,
       and Shot-Cut Stinger Whooshes
     - Automatic Sidechain Ducking (-10 dB smooth envelope whenever commentary voiceover is active)
  3. Esports Broadcast Visual Polish (FFmpeg):
     - 6-frame Stinger flash transitions on `stinger_cut` / `flash_cut`
     - Teal & Orange tactical LUT color grade + subtle vignette
     - Styled `.ass` Esports Broadcast Subtitles (Top-Left Act Badge + Bottom Commentary & Loot/Kill Callout)
"""
import argparse
import array
import json
import math
import os
import platform
import random
import shutil
import subprocess
import tempfile
import wave


SAMPLE_RATE = 44100


def compute_shot_schedule(edl, replay):
    fps = int(edl.get("fps", 60))
    frames = replay.get("frames", [])

    def has_firing_in_window(t0, t1, target_id):
        hits = []
        for fr in frames:
            ft = float(fr.get("t", 0.0))
            if t0 <= ft <= t1:
                for ag in fr.get("agents", []):
                    if ag.get("firing") and (not target_id or ag.get("id") == target_id):
                        hits.append(ft - t0)
                        break
        return hits

    schedule = []
    cursor = 0.0
    for sh in edl.get("shots", []):
        t0, t1 = float(sh["sim_time"][0]), float(sh["sim_time"][1])
        scale = max(0.2, float(sh.get("time_scale", 1.0)))
        slow_win = sh.get("slowmo_window")

        # Match exact frame count logic from blender_import_edl.py v3.0
        cur_t = t0
        base_dt = 1.0 / fps
        n_frames = 0
        kill_vid_offset = None
        while cur_t < t1 and n_frames < fps * 45:
            if slow_win and kill_vid_offset is None and cur_t >= slow_win[0]:
                kill_vid_offset = n_frames / fps
            if slow_win and slow_win[0] <= cur_t <= slow_win[1]:
                cur_t += base_dt * min(scale, 0.45)
            else:
                cur_t += base_dt * min(1.0, scale * 1.25 if slow_win else scale)
            n_frames += 1
        dur = max(0.5, n_frames / fps)
        fire_offsets = [off / scale for off in has_firing_in_window(t0, t1, sh.get("target"))]

        schedule.append({
            "shot": sh,
            "id": sh["id"],
            "start_s": cursor,
            "end_s": cursor + dur,
            "dur_s": dur,
            "n_frames": max(1, n_frames),
            "kill_offset_s": kill_vid_offset,
            "fire_offsets": fire_offsets,
        })
        cursor += dur
    return schedule, cursor


def try_synthesize_tts_clip(text, out_wav_44k, tts_mode="auto", ffmpeg_bin="ffmpeg"):
    """Synthesizes commentary line to 44.1kHz stereo WAV using edge-tts, Windows SAPI, or macOS say."""
    if not text or tts_mode == "none":
        return False

    sys_name = platform.system().lower()
    raw_tmp = out_wav_44k + ".raw"
    ok = False

    if tts_mode in ("auto", "edge-tts") and shutil.which("edge-tts"):
        raw_mp3 = raw_tmp + ".mp3"
        res = subprocess.run(
            ["edge-tts", "--voice", "zh-CN-YunxiNeural", "--rate=+14%", "--text", text, "--write-media", raw_mp3],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if res.returncode == 0 and os.path.isfile(raw_mp3):
            raw_tmp = raw_mp3
            ok = True

    if not ok and tts_mode in ("auto", "sapi") and "windows" in sys_name:
        raw_wav = raw_tmp + ".wav"
        safe_txt = text.replace("'", "").replace('"', "")
        ps_cmd = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = 2; "
            f"$s.SetOutputToWaveFile('{raw_wav}'); "
            f"$s.Speak('{safe_txt}'); "
            "$s.Dispose();"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res.returncode == 0 and os.path.isfile(raw_wav):
            raw_tmp = raw_wav
            ok = True

    if not ok and tts_mode in ("auto", "say") and "darwin" in sys_name and shutil.which("say"):
        raw_aiff = raw_tmp + ".aiff"
        res = subprocess.run(["say", "-r", "215", "-o", raw_aiff, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res.returncode == 0 and os.path.isfile(raw_aiff):
            raw_tmp = raw_aiff
            ok = True

    if not ok:
        return False

    conv = subprocess.run(
        [ffmpeg_bin, "-y", "-i", raw_tmp, "-ar", str(SAMPLE_RATE), "-ac", "2", "-c:a", "pcm_s16le", out_wav_44k],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        os.remove(raw_tmp)
    except OSError:
        pass
    return conv.returncode == 0 and os.path.isfile(out_wav_44k)


def add_stereo_pulse(buf_l, buf_r, start_s, dur_s, fn_sample):
    i0 = max(0, int(start_s * SAMPLE_RATE))
    i1 = min(len(buf_l), int((start_s + dur_s) * SAMPLE_RATE))
    for i in range(i0, i1):
        t = (i - i0) / SAMPLE_RATE
        vl, vr = fn_sample(t, dur_s)
        buf_l[i] += vl
        buf_r[i] += vr


def synthesize_master_audio_wav(schedule, total_dur_s, out_wav_path, tts_mode="auto", ffmpeg_bin="ffmpeg"):
    n_samples = int(math.ceil(total_dur_s * SAMPLE_RATE)) + SAMPLE_RATE
    bgm_l = array.array("f", [0.0]) * n_samples
    bgm_r = array.array("f", [0.0]) * n_samples
    sfx_l = array.array("f", [0.0]) * n_samples
    sfx_r = array.array("f", [0.0]) * n_samples
    vox_l = array.array("f", [0.0]) * n_samples
    vox_r = array.array("f", [0.0]) * n_samples
    duck_env = array.array("f", [1.0]) * n_samples

    rng = random.Random(2162)

    # 1. Voiceover Synthesis & Sidechain Ducking Envelope
    tmp_dir = tempfile.mkdtemp(prefix="deltasim_vox_")
    vox_count = 0
    for item in schedule:
        comm = item["shot"].get("commentary", "")
        if not comm:
            continue
        clip_wav = os.path.join(tmp_dir, f"{item['id']}.wav")
        if try_synthesize_tts_clip(comm, clip_wav, tts_mode=tts_mode, ffmpeg_bin=ffmpeg_bin):
            vox_count += 1
            with wave.open(clip_wav, "rb") as wf:
                raw_frames = wf.readframes(wf.getnframes())
                pcm = array.array("h")
                pcm.frombytes(raw_frames)
                start_idx = int((item["start_s"] + 0.18) * SAMPLE_RATE)
                n_ch = wf.getnchannels()
                clip_len = len(pcm) // n_ch
                for k in range(min(clip_len, n_samples - start_idx)):
                    idx = start_idx + k
                    sl = pcm[k * n_ch] / 32768.0
                    sr = pcm[k * n_ch + (1 if n_ch > 1 else 0)] / 32768.0
                    vox_l[idx] += sl * 1.12
                    vox_r[idx] += sr * 1.12
                    duck_env[idx] = 0.30
    shutil.rmtree(tmp_dir, ignore_errors=True)

    # Smooth sidechain attack/release envelope (60ms attack, 220ms release)
    cur_d = 1.0
    for i in range(n_samples):
        target_d = duck_env[i]
        coeff = 0.0012 if target_d < cur_d else 0.00025
        cur_d += (target_d - cur_d) * coeff
        duck_env[i] = cur_d

    # 2. Tactical 132-BPM Electronic Drum & Bass BGM
    bpm = 132.0
    beat_s = 60.0 / bpm
    bass_roots = [55.0, 55.0, 65.41, 49.0]  # A1, A1, C2, G1 dark tactical progression
    beat_idx = 0
    t_b = 0.0
    while t_b < total_dur_s:
        root_hz = bass_roots[(beat_idx // 4) % len(bass_roots)]
        # 808 Punch Kick on beats 0, 2 and syncopated 3.5
        if beat_idx % 2 == 0:
            add_stereo_pulse(
                bgm_l, bgm_r, t_b, 0.24,
                lambda t, d: ((math.sin(2 * math.pi * (115.0 * math.exp(-t * 16.0) + 42.0) * t) * math.exp(-t * 9.5) * 0.34),) * 2,
            )
        else:
            # Crisp Tactical Snare on beats 1, 3
            add_stereo_pulse(
                bgm_l, bgm_r, t_b, 0.16,
                lambda t, d: (
                    (math.sin(2 * math.pi * 185.0 * t) * 0.4 + (rng.random() * 2 - 1) * 0.6) * math.exp(-t * 22.0) * 0.20,
                    (math.sin(2 * math.pi * 185.0 * t) * 0.4 + (rng.random() * 2 - 1) * 0.6) * math.exp(-t * 22.0) * 0.20,
                ),
            )
        # Driving Sub-Bass Pulse
        add_stereo_pulse(
            bgm_l, bgm_r, t_b, beat_s * 0.92,
            lambda t, d, f=root_hz: (
                math.tanh(math.sin(2 * math.pi * f * t) * 1.7) * min(1.0, t * 35.0) * math.exp(-t * 2.4) * 0.22,
                math.tanh(math.sin(2 * math.pi * (f * 1.003) * t) * 1.7) * min(1.0, t * 35.0) * math.exp(-t * 2.4) * 0.22,
            ),
        )
        # 16th-note Metallic Hi-Hats
        for sub in range(4):
            hat_amp = 0.065 if sub == 2 else 0.035
            add_stereo_pulse(
                bgm_l, bgm_r, t_b + sub * (beat_s * 0.25), 0.045,
                lambda t, d, a=hat_amp: (
                    (rng.random() * 2 - 1) * math.exp(-t * 75.0) * a,
                    (rng.random() * 2 - 1) * math.exp(-t * 75.0) * a * 0.9,
                ),
            )
        t_b += beat_s
        beat_idx += 1

    # 3. Frame-Synced Combat, Skill, Stinger & Rocket SFX
    for item in schedule:
        sh = item["shot"]
        s0 = item["start_s"]
        sid = item["id"]
        trans = sh.get("transition", "hard_cut")

        # Shot-cut Stinger Whoosh
        if trans in ("stinger_cut", "flash_cut") and s0 > 0.1:
            add_stereo_pulse(
                sfx_l, sfx_r, max(0.0, s0 - 0.08), 0.26,
                lambda t, d: (
                    ((rng.random() * 2 - 1) * 0.45 + math.sin(2 * math.pi * (240 + 620 * (t / d)) * t) * 0.35)
                    * math.sin(math.pi * (t / d)) * 0.28,
                ) * 2,
            )

        # Rifle Gunfire Bursts synced to `firing` frames (or 1P combat shots)
        fire_times = item["fire_offsets"] or ([0.7, 1.15, 1.6] if sh.get("mode") == "1p" and "bridge" not in sid else [])
        for fo in fire_times[:6]:
            for bullet_k in range(3):
                bt = s0 + min(item["dur_s"] - 0.15, fo + bullet_k * 0.085)
                add_stereo_pulse(
                    sfx_l, sfx_r, bt, 0.075,
                    lambda t, d: (
                        ((rng.random() * 2 - 1) * 0.75 + math.sin(2 * math.pi * 145.0 * t) * 0.5) * math.exp(-t * 48.0) * 0.36,
                        ((rng.random() * 2 - 1) * 0.75 + math.sin(2 * math.pi * 145.0 * t) * 0.5) * math.exp(-t * 48.0) * 0.34,
                    ),
                )

        # Magnetic Bomb Explosion Roar (`bomb` / `tank`)
        if "bomb" in sid or "tank" in sid:
            add_stereo_pulse(
                sfx_l, sfx_r, s0 + min(2.1, item["dur_s"] * 0.48), 0.95,
                lambda t, d: (
                    (math.sin(2 * math.pi * (68.0 * math.exp(-t * 2.5) + 28.0) * t) * 0.65 + (rng.random() * 2 - 1) * 0.45)
                    * math.exp(-t * 3.4) * 0.52,
                ) * 2,
            )

        # Hackclaw Signal Decoder Sonar Scan Pulse
        if "scan" in sid:
            add_stereo_pulse(
                sfx_l, sfx_r, s0 + 0.6, 0.85,
                lambda t, d: (
                    math.sin(2 * math.pi * (520.0 + 760.0 * (t / d)) * t) * math.exp(-t * 2.8) * 0.28,
                    math.sin(2 * math.pi * (528.0 + 760.0 * (t / d)) * t) * math.exp(-t * 2.8) * 0.28,
                ),
            )

        # Esports Hitmarker + Kill Confirm Dual-Tone Chime at `slowmo_window`!
        if item["kill_offset_s"] is not None or "slain" in sid:
            kt = s0 + (item["kill_offset_s"] if item["kill_offset_s"] is not None else item["dur_s"] * 0.52)
            add_stereo_pulse(
                sfx_l, sfx_r, kt, 0.42,
                lambda t, d: (
                    (math.sin(2 * math.pi * 1318.5 * t) + 0.7 * math.sin(2 * math.pi * 1760.0 * max(0.0, t - 0.055)))
                    * math.exp(-t * 8.5) * 0.30,
                ) * 2,
            )

        # Ascension Rocket Booster Ignition & Liftoff Roar
        if sh.get("mode") == "rocket_cinematic" or "rocket" in sid:
            add_stereo_pulse(
                sfx_l, sfx_r, s0 + 0.4, max(1.0, item["dur_s"] - 0.5),
                lambda t, d: (
                    ((rng.random() * 2 - 1) * 0.55 + math.sin(2 * math.pi * 46.0 * t) * 0.45)
                    * min(1.0, t * 0.9) * 0.38,
                    ((rng.random() * 2 - 1) * 0.55 + math.sin(2 * math.pi * 47.5 * t) * 0.45)
                    * min(1.0, t * 0.9) * 0.38,
                ),
            )

    # 4. Master Limiter & 16-bit Stereo WAV Export
    os.makedirs(os.path.dirname(os.path.abspath(out_wav_path)), exist_ok=True)
    interleaved = array.array("h", [0]) * (n_samples * 2)
    for i in range(n_samples):
        d = duck_env[i]
        ml = math.tanh(bgm_l[i] * d + sfx_l[i] * (0.75 + 0.25 * d) + vox_l[i]) * 0.92
        mr = math.tanh(bgm_r[i] * d + sfx_r[i] * (0.75 + 0.25 * d) + vox_r[i]) * 0.92
        interleaved[i * 2] = max(-32767, min(32767, int(ml * 32767)))
        interleaved[i * 2 + 1] = max(-32767, min(32767, int(mr * 32767)))

    with wave.open(out_wav_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(interleaved.tobytes())
    print(f"[DeltaSim PostPro v3.0] Mastered stereo audio track ({total_dur_s:.1f}s, TTS clips={vox_count}) -> {out_wav_path}")


def fmt_ass_time(sec):
    cs = int(round(max(0.0, sec) * 100))
    h = cs // 360000
    m = (cs % 360000) // 6000
    s = (cs % 6000) // 100
    c = cs % 100
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def write_esports_ass_subtitles(schedule, replay, out_ass_path):
    roster = {r["id"]: r for r in replay.get("roster", [])}
    header = """[Script Info]
Title: DeltaSim v3.0 Pro Esports Broadcast Overlay
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TopActBadge,Microsoft YaHei,28,&H0038BDF8,&H000000FF,&H000F172A,&H96070D14,-1,0,0,0,100,100,1.2,0,3,10,0,7,38,38,32,1
Style: PlayerBar,Microsoft YaHei,26,&H00F8FAFC,&H000000FF,&H000F172A,&HA80B131D,-1,0,0,0,100,100,0.8,0,3,8,0,1,38,38,105,1
Style: MainCallout,Microsoft YaHei,36,&H00FFFFFF,&H0000FFFF,&H00090D16,&H80000000,-1,0,0,0,100,100,1.0,0,1,3.2,1.5,2,60,60,36,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for item in schedule:
        sh = item["shot"]
        t0_str = fmt_ass_time(item["start_s"])
        t1_str = fmt_ass_time(item["end_s"] - 0.04)
        act = sh.get("act", "DELTA SIM PRO OB")
        sub = sh.get("subtitle") or sh.get("commentary") or sh["id"]
        ag = roster.get(sh.get("target", ""), {})
        op_tag = f"主视角: {ag.get('llm_name', '')} · {ag.get('operator', '')}  |  武器: {ag.get('weapon_name', '')} ({ag.get('armor_tier', 5)}级甲)  |  镜头: {sh.get('mode', '3P').upper()}"

        lines.append(f"Dialogue: 2,{t0_str},{t1_str},TopActBadge,,0,0,0,,DELTA SIM // 烽火杯 OB  ·  {act}\n")
        lines.append(f"Dialogue: 2,{t0_str},{t1_str},PlayerBar,,0,0,0,,{op_tag}\n")
        lines.append(f"Dialogue: 3,{t0_str},{t1_str},MainCallout,,0,0,0,,{{\\fad(120,120)}}{sub}\n")

    os.makedirs(os.path.dirname(os.path.abspath(out_ass_path)), exist_ok=True)
    with open(out_ass_path, "w", encoding="utf-8") as f:
        f.writelines(lines)
    print(f"[DeltaSim PostPro v3.0] Generated Esports Broadcast .ass subtitles -> {out_ass_path}")


def build_video_from_shots_or_demo(schedule, edl, renders_dir, input_video, demo_slate, audio_wav, ass_path, out_mp4, ffmpeg_bin="ffmpeg"):
    fps = int(edl.get("fps", 60))
    tmp_dir = tempfile.mkdtemp(prefix="deltasim_vid_")
    concat_list_path = os.path.join(tmp_dir, "concat.txt")
    raw_concat_mp4 = os.path.join(tmp_dir, "raw_concat.mp4")

    try:
        if input_video and os.path.isfile(input_video):
            raw_concat_mp4 = input_video
        else:
            clip_paths = []
            for item in schedule:
                sid = item["id"]
                sh = item["shot"]
                dur = item["dur_s"]
                mp4_cand = os.path.join(renders_dir, f"{sid}.mp4")
                png_first = os.path.join(renders_dir, f"{sid}_0001.png")
                # Also check global frame-numbered PNGs from Blender timeline
                png_glob = sorted(
                    f for f in (os.listdir(renders_dir) if os.path.isdir(renders_dir) else [])
                    if f.startswith(f"{sid}_") and f.endswith(".png")
                )
                clip_out = os.path.join(tmp_dir, f"clip_{sid}.mp4")
                flash_filter = (
                    "eq=brightness='if(lt(t,0.10),0.55*(1-t/0.10),0)':contrast=1.05"
                    if sh.get("transition") in ("stinger_cut", "flash_cut")
                    else "null"
                )

                if os.path.isfile(mp4_cand):
                    subprocess.run(
                        [ffmpeg_bin, "-y", "-i", mp4_cand, "-vf", f"scale=1920:1080,{flash_filter}",
                         "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", clip_out],
                        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    clip_paths.append(clip_out)
                elif os.path.isfile(png_first) or png_glob:
                    first_num = int(png_glob[0].split("_")[-1].split(".")[0]) if png_glob else 1
                    pattern = os.path.join(renders_dir, f"{sid}_%04d.png")
                    subprocess.run(
                        [ffmpeg_bin, "-y", "-framerate", str(fps), "-start_number", str(first_num), "-i", pattern,
                         "-vf", f"scale=1920:1080,{flash_filter}",
                         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", clip_out],
                        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    clip_paths.append(clip_out)
                elif demo_slate:
                    bg_hex = "0x0b1624" if sh.get("mode") != "1p" else "0x091a18"
                    subprocess.run(
                        [ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"color=c={bg_hex}:s=1920x1080:r={fps}:d={dur:.3f}",
                         "-vf", f"drawgrid=w=120:h=120:t=1:c=0x1e293b@0.45,{flash_filter}",
                         "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p", clip_out],
                        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    clip_paths.append(clip_out)

            if not clip_paths:
                print(
                    f"[DeltaSim PostPro v3.0] Audio & ASS subtitles are ready! No rendered shot clips found in '{renders_dir}' yet.\n"
                    "  -> Run Blender render first, or pass `--demo-slate` to test full MP4 mastering right now."
                )
                return False

            with open(concat_list_path, "w", encoding="utf-8") as cf:
                for cp in clip_paths:
                    safe_cp = cp.replace("'", "'\\''")
                    cf.write(f"file '{safe_cp}'\n")
            subprocess.run(
                [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_list_path, "-c", "copy", raw_concat_mp4],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        # Final Grading (Teal & Orange + Vignette + ASS Subtitles) + Master Stereo Audio Mux
        ass_escaped = os.path.abspath(ass_path).replace("\\", "/").replace(":", "\\:")
        vf_chain = (
            "colorbalance=rs=0.05:gs=-0.01:bs=-0.05:rm=-0.03:gm=0.01:bm=0.05:rh=0.07:gh=0.02:bh=-0.04,"
            "eq=contrast=1.06:saturation=1.12,"
            "vignette=PI/5,"
            f"ass='{ass_escaped}'"
        )
        os.makedirs(os.path.dirname(os.path.abspath(out_mp4)), exist_ok=True)
        res = subprocess.run(
            [
                ffmpeg_bin, "-y",
                "-i", raw_concat_mp4,
                "-i", audio_wav,
                "-vf", vf_chain,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k",
                "-shortest",
                out_mp4,
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if res.returncode != 0:
            # Fallback without libass filter if user's ffmpeg build lacks --enable-libass
            vf_no_ass = (
                "colorbalance=rs=0.05:gs=-0.01:bs=-0.05:rm=-0.03:gm=0.01:bm=0.05:rh=0.07:gh=0.02:bh=-0.04,"
                "eq=contrast=1.06:saturation=1.12,vignette=PI/5"
            )
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-i", raw_concat_mp4, "-i", audio_wav,
                    "-vf", vf_no_ass, "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-shortest", out_mp4,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        print(f"[DeltaSim PostPro v3.0] Mastered 1080p60 Esports Highlight MP4 -> {out_mp4}")
        return True
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="DeltaSim v3.0 FFmpeg Esports Audio/Subtitle/Color Post-Production")
    ap.add_argument("--edl", default="replays/gemini_7p_pro_edl.json")
    ap.add_argument("--replay", default="replays/gemini_7p_trial_replay.json")
    ap.add_argument("--renders-dir", default="renders")
    ap.add_argument("--input-video", default="", help="Optional recorded WebM/MP4 instead of Blender renders-dir")
    ap.add_argument("--tts", default="auto", choices=["auto", "edge-tts", "sapi", "say", "none"])
    ap.add_argument("--demo-slate", action="store_true", help="Generate tactical 1080p60 preview video even before Blender frames exist")
    ap.add_argument("--out", default="renders/delta_space_city_pro_highlight.mp4")
    args = ap.parse_args()

    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
    edl = json.load(open(args.edl, encoding="utf-8"))
    replay = json.load(open(args.replay, encoding="utf-8"))

    schedule, total_dur = compute_shot_schedule(edl, replay)
    out_base = os.path.splitext(args.out)[0]
    audio_wav = out_base + "_master_audio.wav"
    ass_path = out_base + "_subtitles.ass"

    synthesize_master_audio_wav(schedule, total_dur, audio_wav, tts_mode=args.tts, ffmpeg_bin=ffmpeg_bin)
    write_esports_ass_subtitles(schedule, replay, ass_path)
    build_video_from_shots_or_demo(
        schedule, edl, args.renders_dir, args.input_video, args.demo_slate,
        audio_wav, ass_path, args.out, ffmpeg_bin=ffmpeg_bin,
    )


if __name__ == "__main__":
    main()
