#!/usr/bin/env python3
"""
DeltaSim v4.0 — 16:9 Pro Esports FFmpeg Audio, 7-Voice Radio Comms & Alpha HUD Post-Production (`tools/post_edit_pro.py`)
=========================================================================================================================
Turns Blender 16:9 rendered shot sequences (`renders/<shot_id>_####.png` or `renders/<shot_id>.mp4`)
or a Web Director recording into a finished `1920x1080 60fps` (`16:9`) Pro Esports Broadcast Highlight MP4:

  1. Dual-Track Voiceover Engine (Shoutcaster + 7-Operator Walkie-Talkie Tactical Radio Comms):
     - Maps all 7 AI slots to 7 distinct neural Mandarin voices (`edge-tts`), optional local ComfyUI TTS HTTP hook
       (`--comfy-tts-url`, compatible with Fish Audio Drama 3 / Breeze TTS 2), or Windows SAPI / macOS `say`.
     - Processes operator `radio_line` monologues through a DSP Walkie-Talkie Bandpass (`340Hz-3.2kHz`), soft
       RF overdrive, and crisp `22ms` Push-To-Talk (PTT) squelch clicks, sequenced cleanly after shoutcaster VO!
  2. Full v4.0 Frame-Synced Procedural Stereo SFX & 132-BPM Tactical BGM (44.1kHz WAV):
     - Synthesizes Tiger-Crouch pneumatic knockdown blasts, Incendiary roaring flames, Data-Knife cyber slices,
       Flash Drone blast + `2920Hz` tactical tinnitus ring, Whirlwind spinning rotor blades, Ceramic Armor-Break
       shatter bursts, and 1P Big-Red Inspect celestial golden chimes alongside gunfire, bombs, scans & rocket roar.
  3. Native `1920x1080` (`16:9`) RGBA Esports Broadcast HUD Overlay Burn-In (`--burn-hud`, default ON):
     - Uses Pillow (`PIL.ImageDraw`) + `data/space_city_base.jpg` to composite the Top Match Bar, Top-Right
       Kill/Armor-Break/Skill Feed, Bottom-Left Live 2D Space City Tactical Radar Minimap, and Bottom-Center
       Operator Telemetry + Visual `3x3` Safe-Box Tetris Grid directly onto Blender `16:9` renders!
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
import urllib.request
import wave

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


SAMPLE_RATE = 44100
CASTER_VOICE = ("zh-CN-YunjianNeural", "+18%", "+0Hz")

# 7 Distinct Neural Voices & Pitch/Rate Profiles for the 7 AI Operators
OPERATOR_VOICE_MAP = {
    "deepseek_vyron":  ("zh-CN-YunxiNeural", "+15%", "-3Hz", 205),
    "claude_hackclaw": ("zh-CN-XiaoxiaoNeural", "+13%", "+4Hz", 220),
    "gemini_luna":     ("zh-CN-XiaoyiNeural", "+11%", "+2Hz", 215),
    "gpt_dwolf":       ("zh-CN-YunyangNeural", "+9%", "-6Hz", 190),
    "qwen_uluru":      ("zh-CN-YunjianNeural", "+7%", "-9Hz", 182),
    "kimi_nox":        ("zh-CN-YunxiaNeural", "+16%", "+0Hz", 225),
    "doubao_stinger":  ("zh-CN-liaoning-XiaobeiNeural", "+12%", "+2Hz", 212),
}


def hex_rgb(h, alpha=255):
    s = (h or "#38bdf8").lstrip("#")
    if len(s) != 6:
        return (56, 189, 248, alpha)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), alpha)


def load_cjk_font(size):
    if not HAS_PIL:
        return None
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ]
    for fp in candidates:
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def sample_replay_frame_at(frames, sim_t):
    if not frames:
        return None
    lo, hi = 0, len(frames) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if float(frames[mid].get("t", 0.0)) <= sim_t:
            lo = mid
        else:
            hi = mid - 1
    return frames[lo]


def compute_shot_schedule(edl, replay):
    fps = int(edl.get("fps", 60))
    frames = replay.get("frames", [])

    schedule = []
    cursor = 0.0
    for sh in edl.get("shots", []):
        t0, t1 = float(sh["sim_time"][0]), float(sh["sim_time"][1])
        scale = max(0.2, float(sh.get("time_scale", 1.0)))
        slow_win = sh.get("slowmo_window")

        cur_t = t0
        base_dt = 1.0 / fps
        n_frames = 0
        kill_vid_offset = None
        sim_at_frame = []
        while cur_t < t1 and n_frames < fps * 45:
            sim_at_frame.append(cur_t)
            if slow_win and kill_vid_offset is None and cur_t >= slow_win[0]:
                kill_vid_offset = n_frames / fps
            if slow_win and slow_win[0] <= cur_t <= slow_win[1]:
                cur_t += base_dt * min(scale, 0.45)
            else:
                cur_t += base_dt * min(1.0, scale * 1.25 if slow_win else scale)
            n_frames += 1
        if not sim_at_frame:
            sim_at_frame = [t0]
        dur = max(0.5, n_frames / fps)
        fire_offsets, skill_offsets = scan_window_cues_safe(frames, t0, t1, sh.get("target"), scale)

        schedule.append({
            "shot": sh,
            "id": sh["id"],
            "start_s": cursor,
            "end_s": cursor + dur,
            "dur_s": dur,
            "n_frames": max(1, n_frames),
            "sim_times": sim_at_frame,
            "kill_offset_s": kill_vid_offset,
            "fire_offsets": fire_offsets,
            "skill_offsets": skill_offsets,
        })
        cursor += dur
    return schedule, cursor


def scan_window_cues_safe(frames, t0, t1, target_id, scale):
    fires, skills_seen = [], {}
    for fr in frames:
        ft = float(fr.get("t", 0.0))
        if t0 <= ft <= t1:
            rel_vid = max(0.0, (ft - t0) / max(0.25, scale))
            for ag in fr.get("agents", []):
                if ag.get("firing") and (not target_id or ag.get("id") == target_id):
                    fires.append(rel_vid)
                    break
                if ag.get("pose") == "inspect_red" and "red_inspect" not in skills_seen:
                    skills_seen["red_inspect"] = rel_vid
            for sk in (fr.get("skills") or []):
                k = sk.get("k", "")
                if k and k not in skills_seen:
                    skills_seen[k] = rel_vid
            if (fr.get("fires") or []) and "uluru_incendiary" not in skills_seen:
                skills_seen["uluru_incendiary"] = rel_vid
    return fires, skills_seen


def try_synthesize_tts_clip(text, out_wav_44k, tts_mode="auto", ffmpeg_bin="ffmpeg",
                            voice_spec=CASTER_VOICE, say_rate=215, comfy_tts_url="", speaker_id="caster"):
    """Synthesizes speech to 44.1kHz stereo WAV via ComfyUI HTTP TTS, 7-voice edge-tts, Windows SAPI, or macOS say."""
    if not text or tts_mode == "none":
        return False

    sys_name = platform.system().lower()
    raw_tmp = out_wav_44k + ".raw"
    ok = False

    # Optional Local ComfyUI / Fish Audio Drama 3 / Breeze TTS 2 HTTP Endpoint
    if comfy_tts_url:
        try:
            payload = json.dumps({"text": text, "speaker": speaker_id}).encode("utf-8")
            req = urllib.request.Request(comfy_tts_url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                wav_bytes = resp.read()
                if len(wav_bytes) > 256:
                    raw_http = raw_tmp + ".wav"
                    with open(raw_http, "wb") as hf:
                        hf.write(wav_bytes)
                    raw_tmp = raw_http
                    ok = True
        except Exception:
            ok = False

    if not ok and tts_mode in ("auto", "edge-tts") and shutil.which("edge-tts"):
        v_name, v_rate, v_pitch = voice_spec[0], voice_spec[1], voice_spec[2]
        raw_mp3 = raw_tmp + ".mp3"
        cmd = ["edge-tts", "--voice", v_name, "--rate=" + v_rate, "--pitch=" + v_pitch, "--text", text, "--write-media", raw_mp3]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res.returncode == 0 and os.path.isfile(raw_mp3):
            raw_tmp = raw_mp3
            ok = True

    if not ok and tts_mode in ("auto", "sapi") and "windows" in sys_name:
        raw_wav = raw_tmp + ".wav"
        safe_txt = text.replace("'", "").replace('"', "")
        sapi_rate = 2 if speaker_id == "caster" else 3
        ps_cmd = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {sapi_rate}; "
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
        res = subprocess.run(["say", "-r", str(say_rate), "-o", raw_aiff, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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


def apply_walkie_talkie_radio_dsp(mono_samples, rng):
    """Applies 340Hz-3.2kHz tactical radio bandpass, soft overdrive saturation & 22ms PTT squelch clicks!"""
    n = len(mono_samples)
    out = array.array("f", [0.0]) * n
    # 1st-order HPF (~340 Hz) + LPF (~3200 Hz) at 44.1 kHz
    hp_alpha = 0.953
    lp_alpha = 0.365
    prev_x = 0.0
    hp_y = 0.0
    lp_y = 0.0
    click_n = min(n // 4, int(0.022 * SAMPLE_RATE))

    for i in range(n):
        x = mono_samples[i]
        hp_y = hp_alpha * (hp_y + x - prev_x)
        prev_x = x
        lp_y = lp_y + lp_alpha * (hp_y - lp_y)
        # Tactical headset drive + subtle RF noise floor
        driven = math.tanh(lp_y * 2.25) * 0.84 + (rng.random() * 2.0 - 1.0) * 0.007
        out[i] = driven

    # Crisp Push-To-Talk (PTT) squelch click at open & close
    for k in range(click_n):
        env = math.exp(-k / (0.005 * SAMPLE_RATE))
        ptt = (math.sin(2 * math.pi * 1980.0 * (k / SAMPLE_RATE)) * 0.55 + (rng.random() * 2 - 1) * 0.45) * env * 0.32
        out[k] += ptt
        out[n - 1 - k] += ptt * 0.85
    return out


def add_stereo_pulse(buf_l, buf_r, start_s, dur_s, fn_sample):
    i0 = max(0, int(start_s * SAMPLE_RATE))
    i1 = min(len(buf_l), int((start_s + dur_s) * SAMPLE_RATE))
    for i in range(i0, i1):
        t = (i - i0) / SAMPLE_RATE
        vl, vr = fn_sample(t, dur_s)
        buf_l[i] += vl
        buf_r[i] += vr


def synthesize_master_audio_wav(schedule, total_dur_s, out_wav_path, tts_mode="auto", ffmpeg_bin="ffmpeg", comfy_tts_url=""):
    n_samples = int(math.ceil(total_dur_s * SAMPLE_RATE)) + SAMPLE_RATE
    bgm_l = array.array("f", [0.0]) * n_samples
    bgm_r = array.array("f", [0.0]) * n_samples
    sfx_l = array.array("f", [0.0]) * n_samples
    sfx_r = array.array("f", [0.0]) * n_samples
    vox_l = array.array("f", [0.0]) * n_samples
    vox_r = array.array("f", [0.0]) * n_samples
    duck_env = array.array("f", [1.0]) * n_samples

    rng = random.Random(2201)

    # 1. Dual-Track Voiceover: Studio Shoutcaster + 7-Persona Walkie-Talkie Operator Radio Comms
    tmp_dir = tempfile.mkdtemp(prefix="deltasim_vox4_")
    caster_count = 0
    radio_count = 0
    used_radio_lines = set()

    for item in schedule:
        sh = item["shot"]
        comm = sh.get("commentary", "")
        caster_end_s = item["start_s"] + 0.14

        if comm:
            clip_wav = os.path.join(tmp_dir, f"{item['id']}_caster.wav")
            if try_synthesize_tts_clip(comm, clip_wav, tts_mode=tts_mode, ffmpeg_bin=ffmpeg_bin,
                                       voice_spec=CASTER_VOICE, say_rate=215, comfy_tts_url=comfy_tts_url, speaker_id="caster"):
                caster_count += 1
                with wave.open(clip_wav, "rb") as wf:
                    pcm = array.array("h")
                    pcm.frombytes(wf.readframes(wf.getnframes()))
                    n_ch = wf.getnchannels()
                    clip_len = len(pcm) // n_ch
                    start_idx = int(caster_end_s * SAMPLE_RATE)
                    max_copy = min(clip_len, max(0, int((item["end_s"] - 0.05) * SAMPLE_RATE) - start_idx), n_samples - start_idx)
                    for k in range(max_copy):
                        idx = start_idx + k
                        vox_l[idx] += (pcm[k * n_ch] / 32768.0) * 1.12
                        vox_r[idx] += (pcm[k * n_ch + (1 if n_ch > 1 else 0)] / 32768.0) * 1.12
                        duck_env[idx] = 0.28
                    caster_end_s += max_copy / SAMPLE_RATE

        # Operator Tactical Walkie-Talkie Radio Comms (sequenced cleanly after shoutcaster if window allows!)
        r_line = (sh.get("radio_line") or "").strip()
        r_spk = sh.get("radio_speaker") or sh.get("target") or "deepseek_vyron"
        rem_window = item["end_s"] - (caster_end_s + 0.16)
        if r_line and rem_window >= 1.25 and (r_spk, r_line[:14]) not in used_radio_lines:
            used_radio_lines.add((r_spk, r_line[:14]))
            v_prof = OPERATOR_VOICE_MAP.get(r_spk, ("zh-CN-YunxiNeural", "+14%", "+0Hz", 205))
            r_wav = os.path.join(tmp_dir, f"{item['id']}_radio.wav")
            short_line = r_line[:26]
            if try_synthesize_tts_clip(short_line, r_wav, tts_mode=tts_mode, ffmpeg_bin=ffmpeg_bin,
                                       voice_spec=v_prof[:3], say_rate=v_prof[3], comfy_tts_url=comfy_tts_url, speaker_id=r_spk):
                radio_count += 1
                with wave.open(r_wav, "rb") as wf:
                    pcm = array.array("h")
                    pcm.frombytes(wf.readframes(wf.getnframes()))
                    n_ch = wf.getnchannels()
                    clip_len = len(pcm) // n_ch
                    mono = array.array("f", [pcm[k * n_ch] / 32768.0 for k in range(clip_len)])
                    radio_sig = apply_walkie_talkie_radio_dsp(mono, rng)
                    r_start_idx = int((caster_end_s + 0.16) * SAMPLE_RATE)
                    max_r = min(len(radio_sig), max(0, int((item["end_s"] - 0.04) * SAMPLE_RATE) - r_start_idx), n_samples - r_start_idx)
                    # Slight stereo headset pan per operator so team comms feel spatialized!
                    pan_l, pan_r = (0.98, 0.78) if (hash(r_spk) % 2 == 0) else (0.78, 0.98)
                    for k in range(max_r):
                        idx = r_start_idx + k
                        vox_l[idx] += radio_sig[k] * pan_l
                        vox_r[idx] += radio_sig[k] * pan_r
                        duck_env[idx] = 0.30

    shutil.rmtree(tmp_dir, ignore_errors=True)

    # Smooth sidechain envelope
    cur_d = 1.0
    for i in range(n_samples):
        target_d = duck_env[i]
        coeff = 0.0012 if target_d < cur_d else 0.00025
        cur_d += (target_d - cur_d) * coeff
        duck_env[i] = cur_d

    # 2. Tactical 132-BPM Electronic Drum & Sub-Bass BGM
    bpm = 132.0
    beat_s = 60.0 / bpm
    bass_roots = [55.0, 55.0, 65.41, 49.0]
    beat_idx = 0
    t_b = 0.0
    while t_b < total_dur_s:
        root_hz = bass_roots[(beat_idx // 4) % len(bass_roots)]
        if beat_idx % 2 == 0:
            add_stereo_pulse(
                bgm_l, bgm_r, t_b, 0.24,
                lambda t, d: ((math.sin(2 * math.pi * (115.0 * math.exp(-t * 16.0) + 42.0) * t) * math.exp(-t * 9.5) * 0.33),) * 2,
            )
        else:
            add_stereo_pulse(
                bgm_l, bgm_r, t_b, 0.16,
                lambda t, d: (
                    (math.sin(2 * math.pi * 185.0 * t) * 0.4 + (rng.random() * 2 - 1) * 0.6) * math.exp(-t * 22.0) * 0.19,
                    (math.sin(2 * math.pi * 185.0 * t) * 0.4 + (rng.random() * 2 - 1) * 0.6) * math.exp(-t * 22.0) * 0.19,
                ),
            )
        add_stereo_pulse(
            bgm_l, bgm_r, t_b, beat_s * 0.92,
            lambda t, d, f=root_hz: (
                math.tanh(math.sin(2 * math.pi * f * t) * 1.7) * min(1.0, t * 35.0) * math.exp(-t * 2.4) * 0.21,
                math.tanh(math.sin(2 * math.pi * (f * 1.003) * t) * 1.7) * min(1.0, t * 35.0) * math.exp(-t * 2.4) * 0.21,
            ),
        )
        for sub in range(4):
            hat_amp = 0.062 if sub == 2 else 0.032
            add_stereo_pulse(
                bgm_l, bgm_r, t_b + sub * (beat_s * 0.25), 0.045,
                lambda t, d, a=hat_amp: (
                    (rng.random() * 2 - 1) * math.exp(-t * 75.0) * a,
                    (rng.random() * 2 - 1) * math.exp(-t * 75.0) * a * 0.9,
                ),
            )
        t_b += beat_s
        beat_idx += 1

    # 3. Complete v4.0 Frame-Synced Combat, Sub-Skill, Tinnitus, Armor-Break & Big-Red Inspect SFX!
    for item in schedule:
        sh = item["shot"]
        s0 = item["start_s"]
        sid = item["id"]
        sub_txt = sh.get("subtitle", "")
        sk_offs = item["skill_offsets"]
        trans = sh.get("transition", "hard_cut")

        if trans in ("stinger_cut", "flash_cut") and s0 > 0.1:
            add_stereo_pulse(
                sfx_l, sfx_r, max(0.0, s0 - 0.08), 0.26,
                lambda t, d: (
                    ((rng.random() * 2 - 1) * 0.45 + math.sin(2 * math.pi * (240 + 620 * (t / d)) * t) * 0.35)
                    * math.sin(math.pi * (t / d)) * 0.26,
                ) * 2,
            )

        fire_times = item["fire_offsets"] or ([0.7, 1.15, 1.6] if (sh.get("mode") == "1p" and "red_inspect" not in sid and "bridge" not in sid) else [])
        for fo in fire_times[:6]:
            for bullet_k in range(3):
                bt = s0 + min(item["dur_s"] - 0.12, fo + bullet_k * 0.085)
                add_stereo_pulse(
                    sfx_l, sfx_r, bt, 0.075,
                    lambda t, d: (
                        ((rng.random() * 2 - 1) * 0.75 + math.sin(2 * math.pi * 145.0 * t) * 0.5) * math.exp(-t * 48.0) * 0.35,
                        ((rng.random() * 2 - 1) * 0.75 + math.sin(2 * math.pi * 145.0 * t) * 0.5) * math.exp(-t * 48.0) * 0.33,
                    ),
                )

        # Vyron Tiger-Crouch Compressed-Air Pneumatic Blast (`vyron_knockdown`)
        if "vyron_knockdown" in sk_offs or "虎蹲炮" in sub_txt:
            kt0 = s0 + min(item["dur_s"] - 0.5, sk_offs.get("vyron_knockdown", 0.55))
            add_stereo_pulse(
                sfx_l, sfx_r, kt0, 0.68,
                lambda t, d: (
                    (math.sin(2 * math.pi * (128.0 * math.exp(-t * 8.5) + 34.0) * t) * 0.72 + (rng.random() * 2 - 1) * math.exp(-t * 14.0) * 0.55)
                    * math.exp(-t * 3.8) * 0.56,
                ) * 2,
            )

        # Uluru Compound Incendiary Roaring Fire Sea (`uluru_incendiary`)
        if "uluru_incendiary" in sk_offs or "燃烧弹" in sub_txt:
            ft0 = s0 + min(item["dur_s"] - 0.6, sk_offs.get("uluru_incendiary", 0.50))
            add_stereo_pulse(
                sfx_l, sfx_r, ft0, min(1.8, item["dur_s"] - 0.2),
                lambda t, d: (
                    ((rng.random() * 2 - 1) * (0.45 + 0.35 * math.sin(2 * math.pi * 19.0 * t)) + math.sin(2 * math.pi * 92.0 * t) * 0.25)
                    * min(1.0, t * 8.0) * math.exp(-t * 1.15) * 0.34,
                ) * 2,
            )

        # Hackclaw Cyber Data-Knife Electronic Slice (`hackclaw_knife`)
        if "hackclaw_knife" in sk_offs or "数据飞刀" in sub_txt:
            dt0 = s0 + min(item["dur_s"] - 0.45, sk_offs.get("hackclaw_knife", 0.45))
            add_stereo_pulse(
                sfx_l, sfx_r, dt0, 0.52,
                lambda t, d: (
                    math.sin(2 * math.pi * (1680.0 - 1120.0 * (t / d) + 140.0 * math.sin(2 * math.pi * 48.0 * t)) * t)
                    * math.exp(-t * 5.2) * 0.30,
                ) * 2,
            )

        # Hackclaw Flash Drone Detonation + 2920Hz High-Frequency Tactical Tinnitus Ring (`hackclaw_flash`)
        if "hackclaw_flash" in sk_offs or "闪光巡飞器" in sub_txt or "致盲" in sub_txt:
            flt0 = s0 + min(item["dur_s"] - 0.6, sk_offs.get("hackclaw_flash", 0.48))
            add_stereo_pulse(
                sfx_l, sfx_r, flt0, 1.65,
                lambda t, d: (
                    ((rng.random() * 2 - 1) * math.exp(-t * 36.0) * 0.65
                     + math.sin(2 * math.pi * 2920.0 * t) * min(1.0, t * 14.0) * math.exp(-t * 1.55) * 0.22),
                    ((rng.random() * 2 - 1) * math.exp(-t * 36.0) * 0.65
                     + math.sin(2 * math.pi * 2926.0 * t) * min(1.0, t * 14.0) * math.exp(-t * 1.55) * 0.22),
                ),
            )

        # Nox Whirlwind Spinning 4-Blade Rotor (`nox_blade`)
        if "nox_blade" in sk_offs or "旋刃" in sub_txt:
            nt0 = s0 + min(item["dur_s"] - 0.5, sk_offs.get("nox_blade", 0.45))
            add_stereo_pulse(
                sfx_l, sfx_r, nt0, 0.85,
                lambda t, d: (
                    math.sin(2 * math.pi * (420.0 + 380.0 * math.sin(2 * math.pi * 16.0 * t)) * t)
                    * math.exp(-t * 2.6) * 0.28,
                ) * 2,
            )

        # Ceramic/Titanium Armor-Break Shatter (`armor_break`)
        if "armor_break" in sk_offs or "碎甲" in sub_txt:
            abt0 = s0 + min(item["dur_s"] - 0.4, sk_offs.get("armor_break", 0.55))
            add_stereo_pulse(
                sfx_l, sfx_r, abt0, 0.44,
                lambda t, d: (
                    ((math.sin(2 * math.pi * 1940.0 * t) + 0.75 * math.sin(2 * math.pi * 2780.0 * t)) * math.exp(-t * 14.0)
                     + (rng.random() * 2 - 1) * math.exp(-t * 26.0) * 0.55) * 0.34,
                ) * 2,
            )

        # 1P Big-Red Inspect Celestial Golden Major-9th Arpeggio Chime (`red_inspect`)
        if "red_inspect" in sid or "red_inspect" in sk_offs or "大红" in sub_txt:
            rt0 = s0 + 0.18
            notes = [523.25, 659.25, 783.99, 987.77, 1174.66]  # C5-E5-G5-B5-D6 golden loot reveal!
            for ni_c, hz in enumerate(notes):
                add_stereo_pulse(
                    sfx_l, sfx_r, rt0 + ni_c * 0.09, 0.85,
                    lambda t, d, f=hz: (
                        (math.sin(2 * math.pi * f * t) + 0.35 * math.sin(2 * math.pi * f * 2.0 * t))
                        * min(1.0, t * 40.0) * math.exp(-t * 3.2) * 0.22,
                    ) * 2,
                )

        if "bomb" in sid or "tank" in sid or "vyron_bomb" in sk_offs:
            add_stereo_pulse(
                sfx_l, sfx_r, s0 + min(1.8, item["dur_s"] * 0.45), 0.95,
                lambda t, d: (
                    (math.sin(2 * math.pi * (68.0 * math.exp(-t * 2.5) + 28.0) * t) * 0.65 + (rng.random() * 2 - 1) * 0.45)
                    * math.exp(-t * 3.4) * 0.50,
                ) * 2,
            )

        if "scan" in sid or "hackclaw_scan" in sk_offs:
            add_stereo_pulse(
                sfx_l, sfx_r, s0 + 0.5, 0.85,
                lambda t, d: (
                    math.sin(2 * math.pi * (520.0 + 760.0 * (t / d)) * t) * math.exp(-t * 2.8) * 0.27,
                    math.sin(2 * math.pi * (528.0 + 760.0 * (t / d)) * t) * math.exp(-t * 2.8) * 0.27,
                ),
            )

        if item["kill_offset_s"] is not None or "kill" in sid:
            kt = s0 + (item["kill_offset_s"] if item["kill_offset_s"] is not None else item["dur_s"] * 0.52)
            add_stereo_pulse(
                sfx_l, sfx_r, kt, 0.42,
                lambda t, d: (
                    (math.sin(2 * math.pi * 1318.5 * t) + 0.7 * math.sin(2 * math.pi * 1760.0 * max(0.0, t - 0.055)))
                    * math.exp(-t * 8.5) * 0.30,
                ) * 2,
            )

        if sh.get("mode") == "rocket_cinematic" or "rocket" in sid:
            add_stereo_pulse(
                sfx_l, sfx_r, s0 + 0.35, max(1.0, item["dur_s"] - 0.4),
                lambda t, d: (
                    ((rng.random() * 2 - 1) * 0.55 + math.sin(2 * math.pi * 46.0 * t) * 0.45) * min(1.0, t * 0.9) * 0.38,
                    ((rng.random() * 2 - 1) * 0.55 + math.sin(2 * math.pi * 47.5 * t) * 0.45) * min(1.0, t * 0.9) * 0.38,
                ),
            )

    os.makedirs(os.path.dirname(os.path.abspath(out_wav_path)), exist_ok=True)
    interleaved = array.array("h", [0]) * (n_samples * 2)
    for i in range(n_samples):
        d = duck_env[i]
        ml = math.tanh(bgm_l[i] * d + sfx_l[i] * (0.76 + 0.24 * d) + vox_l[i]) * 0.92
        mr = math.tanh(bgm_r[i] * d + sfx_r[i] * (0.76 + 0.24 * d) + vox_r[i]) * 0.92
        interleaved[i * 2] = max(-32767, min(32767, int(ml * 32767)))
        interleaved[i * 2 + 1] = max(-32767, min(32767, int(mr * 32767)))

    with wave.open(out_wav_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(interleaved.tobytes())
    print(f"[DeltaSim PostPro v4.0] Mastered 16:9 stereo audio ({total_dur_s:.1f}s | Shoutcaster={caster_count}, RadioComms={radio_count}) -> {out_wav_path}")


def render_16x9_hud_overlay_video(schedule, replay, base_map_jpg, out_hud_mov, hud_fps=4, ffmpeg_bin="ffmpeg"):
    """Renders a 1920x1080 RGBA transparent Esports Broadcast HUD overlay stream via Pillow + FFmpeg PNG-codec MOV."""
    if not HAS_PIL:
        return False

    W, H = 1920, 1080
    f_sm = load_cjk_font(17)
    f_md = load_cjk_font(22)
    f_lg = load_cjk_font(28)
    f_xl = load_cjk_font(34)

    map_img = None
    if base_map_jpg and os.path.isfile(base_map_jpg):
        try:
            map_img = Image.open(base_map_jpg).convert("RGBA").resize((1400, 1850))
        except Exception:
            map_img = None

    roster = {r["id"]: r for r in replay.get("roster", [])}
    frames = replay.get("frames", [])
    events = replay.get("events", [])
    total_dur = schedule[-1]["end_s"] if schedule else 1.0
    n_hud_frames = max(1, int(math.ceil(total_dur * hud_fps)))

    cmd = [
        ffmpeg_bin, "-y",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(hud_fps),
        "-i", "-",
        "-c:v", "png",
        out_hud_mov,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    shot_ptr = 0
    try:
        for hf in range(n_hud_frames):
            vt = hf / hud_fps
            while shot_ptr + 1 < len(schedule) and vt >= schedule[shot_ptr]["end_s"]:
                shot_ptr += 1
            item = schedule[shot_ptr]
            sh = item["shot"]
            local_ratio = max(0.0, min(1.0, (vt - item["start_s"]) / max(0.05, item["dur_s"])))
            s_idx = min(len(item["sim_times"]) - 1, int(local_ratio * len(item["sim_times"])))
            sim_t = item["sim_times"][s_idx]
            fr = sample_replay_frame_at(frames, sim_t) or {}

            canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            dr = ImageDraw.Draw(canvas)

            # 1. Top 16:9 Esports Match Bar
            alive_cnt = sum(1 for a in fr.get("agents", []) if a.get("alive", True) and not a.get("ext", False)) or 7
            mm, ss = divmod(int(sim_t), 60)
            dr.rounded_rectangle((32, 22, 920, 74), radius=10, fill=(9, 15, 26, 208), outline=(56, 189, 248, 120), width=2)
            dr.text((48, 33), f"DELTA SIM v4.0 // 绝密航天 16:9 OB   |   {sh.get('act', '焦点战')}   |   局内 {mm:02d}:{ss:02d}   |   在场 {alive_cnt}/7", font=f_md, fill=(241, 245, 249, 255))

            # 2. Top-Right Live Kill / Armor-Break / Big-Red / Skill Feed
            rec_evs = [e for e in events if (sim_t - 22.0) <= float(e.get("t", 0.0)) <= (sim_t + 0.8) and e.get("kind") in ("pvp_kill", "armor_break", "red_loot", "skill_counter", "boss_kill", "extract_ok")][-3:]
            ey = 24
            for ev in reversed(rec_evs):
                etxt = (ev.get("text") or "")[:36]
                ecol = (250, 204, 21, 230) if ev.get("kind") == "red_loot" else ((248, 113, 113, 230) if ev.get("kind") == "pvp_kill" else (56, 189, 248, 220))
                dr.rounded_rectangle((1320, ey, 1888, ey + 38), radius=8, fill=(11, 19, 31, 204), outline=ecol, width=2)
                dr.text((1334, ey + 8), etxt, font=f_sm, fill=(248, 250, 252, 255))
                ey += 44

            # Resolve Focused Operator State
            tid = sh.get("target") or "deepseek_vyron"
            rmeta = roster.get(tid, {})
            f_ag = next((a for a in fr.get("agents", []) if a.get("id") == tid), None) or {}
            ax = float(f_ag.get("x", 686.0))
            ay = float(f_ag.get("y", 765.0))
            az = float(f_ag.get("z", 0.0))
            ayaw = float(f_ag.get("yaw", 0.0))
            ahp = max(0, min(100, int(round(f_ag.get("hp", 100)))))
            aarm = max(0, min(125, int(round(f_ag.get("arm", 100)))))
            atier = int(f_ag.get("at", rmeta.get("armor_tier", 5)))
            aval = int(f_ag.get("sval", 0)) + int(f_ag.get("fval", 0))
            acol = hex_rgb(rmeta.get("color", "#38bdf8"))

            # 3. Bottom-Left 232x232 Dynamic 2D Space City Tactical Radar Minimap
            mx0, my0, msz = 34, 814, 232
            dr.rounded_rectangle((mx0 - 4, my0 - 28, mx0 + msz + 4, my0 + msz + 4), radius=12, fill=(9, 15, 26, 220), outline=(71, 85, 105, 190), width=2)
            dr.text((mx0 + 6, my0 - 24), f"战术雷达 · {f_ag.get('fl', '1F')} ({az:+.1f}m)", font=f_sm, fill=(148, 163, 184, 255))
            half_r = 175
            if map_img is not None:
                cx0 = int(max(0, min(1400 - half_r * 2, ax - half_r)))
                cy0 = int(max(0, min(1850 - half_r * 2, ay - half_r)))
                crop = map_img.crop((cx0, cy0, cx0 + half_r * 2, cy0 + half_r * 2)).resize((msz, msz))
                canvas.paste(crop, (mx0, my0))
            else:
                cx0, cy0 = ax - half_r, ay - half_r
                dr.rectangle((mx0, my0, mx0 + msz, my0 + msz), fill=(15, 23, 42, 235))

            def to_mini(px, py):
                ux = (px - cx0) / (half_r * 2.0) * msz
                uy = (py - cy0) / (half_r * 2.0) * msz
                return mx0 + max(6, min(msz - 6, ux)), my0 + max(6, min(msz - 6, uy))

            for sm in (fr.get("smokes") or []):
                sx_m, sy_m = to_mini(sm["x"], sm["y"])
                dr.ellipse((sx_m - 14, sy_m - 14, sx_m + 14, sy_m + 14), fill=(203, 213, 225, 110))
            for fz in (fr.get("fires") or []):
                fx_m, fy_m = to_mini(fz["x"], fz["y"])
                dr.ellipse((fx_m - 13, fy_m - 13, fx_m + 13, fy_m + 13), fill=(234, 88, 12, 150), outline=(251, 146, 60, 220))

            fx_p, fy_p = to_mini(ax, ay)
            fov_l = (fx_p + math.cos(ayaw - 0.45) * 42, fy_p + math.sin(ayaw - 0.45) * 42)
            fov_r = (fx_p + math.cos(ayaw + 0.45) * 42, fy_p + math.sin(ayaw + 0.45) * 42)
            dr.polygon([(fx_p, fy_p), fov_l, fov_r], fill=(acol[0], acol[1], acol[2], 72))

            for oa in fr.get("agents", []):
                if not oa.get("alive", True) or oa.get("ext", False):
                    continue
                ox_p, oy_p = to_mini(oa["x"], oa["y"])
                ocol = hex_rgb(roster.get(oa["id"], {}).get("color", "#94a3b8"))
                rad_d = 6 if oa["id"] == tid else 4
                dr.ellipse((ox_p - rad_d, oy_p - rad_d, ox_p + rad_d, oy_p + rad_d), fill=ocol, outline=(255, 255, 255, 240))

            # 4. Bottom-Center Pro Operator Telemetry Card + Visual 3x3 Safe-Box Tetris Grid
            bx0, by0, bx1, by1 = 292, 916, 1630, 1052
            dr.rounded_rectangle((bx0, by0, bx1, by1), radius=14, fill=(9, 15, 26, 222), outline=acol, width=2)
            dr.rectangle((bx0, by0, bx0 + 10, by1), fill=acol)

            op_title = f"{rmeta.get('llm_name', tid)} · {rmeta.get('operator', '')}"
            wp_title = f"{rmeta.get('weapon_name', 'M4A1')}  |  {atier}级护甲  |  击杀 {f_ag.get('k', 0)}  |  {sh.get('mode', '3p').upper()}"
            dr.text((bx0 + 26, by0 + 14), op_title, font=f_lg, fill=(255, 255, 255, 255))
            dr.text((bx0 + 26, by0 + 50), wp_title, font=f_sm, fill=(148, 163, 184, 255))

            # HP & Armor Bars
            dr.rectangle((bx0 + 26, by0 + 84, bx0 + 346, by0 + 100), fill=(30, 41, 59, 240))
            hp_col = (74, 222, 128, 255) if ahp > 45 else (248, 113, 113, 255)
            dr.rectangle((bx0 + 26, by0 + 84, bx0 + 26 + int(3.2 * ahp), by0 + 100), fill=hp_col)
            dr.text((bx0 + 356, by0 + 80), f"HP {ahp}", font=f_sm, fill=hp_col)

            dr.rectangle((bx0 + 26, by0 + 108, bx0 + 346, by0 + 120), fill=(30, 41, 59, 240))
            arm_col = (56, 189, 248, 255) if aarm > 0 else (239, 68, 68, 255)
            dr.rectangle((bx0 + 26, by0 + 108, bx0 + 26 + int(3.2 * min(100, aarm)), by0 + 120), fill=arm_col)
            dr.text((bx0 + 356, by0 + 103), ("💥已碎甲!" if aarm <= 0 else f"甲 {aarm}"), font=f_sm, fill=arm_col)

            # Active Tactical State Pill (`1P双手检视大红` / `Q/E探头` / `虎蹲击倒` / `闪光致盲` / `重伤禁疗`)
            st_badges = []
            if f_ag.get("pose") == "inspect_red" or "red_inspect" in item["id"]:
                st_badges.append(("✨ 1P检视绝世大红", (250, 204, 21, 245)))
            if f_ag.get("cc") == "knockdown":
                st_badges.append(("💥 虎蹲震翻倒地", (34, 211, 238, 245)))
            elif f_ag.get("cc") == "blind":
                st_badges.append(("⚡ 闪光捂眼致盲", (253, 224, 71, 245)))
            elif f_ag.get("cc") == "silence":
                st_badges.append(("🔇 飞刀骇入禁技", (192, 132, 252, 245)))
            elif f_ag.get("cc") == "bleed":
                st_badges.append(("🩸 旋刃流血禁疗", (244, 63, 94, 245)))
            if f_ag.get("lean"):
                st_badges.append(("👀 E侧身探头" if f_ag["lean"] > 0 else "👀 Q侧身探头", (56, 189, 248, 235)))
            elif f_ag.get("crouch"):
                st_badges.append(("🛡 蹲姿压枪", (148, 163, 184, 230)))

            sx_b = bx0 + 455
            for btxt, bcol in st_badges[:2]:
                dr.rounded_rectangle((sx_b, by0 + 16, sx_b + 188, by0 + 48), radius=8, fill=(15, 23, 42, 240), outline=bcol, width=2)
                dr.text((sx_b + 12, by0 + 22), btxt, font=f_sm, fill=bcol)
                sx_b += 198

            # Live Commentary / Operator Radio Subtitle inside Bottom Card
            sub_line = (sh.get("subtitle") or "")[:42]
            dr.text((bx0 + 455, by0 + 62), sub_line, font=f_md, fill=(248, 250, 252, 255))
            if sh.get("radio_line"):
                dr.text((bx0 + 455, by0 + 96), f"📻 队内麦: “{sh['radio_line'][:36]}”", font=f_sm, fill=(250, 204, 21, 240))

            # Visual 3x3 Ultimate Safe-Box Grid + Net Haff-Coin Haul on Right Side of Card
            gx0, gy0, csz = bx1 - 315, by0 + 18, 32
            dr.text((gx0 + 112, gy0 + 2), "3×3 安全箱", font=f_sm, fill=(251, 191, 36, 255))
            dr.text((gx0 + 112, gy0 + 28), f"{aval:,}", font=f_xl, fill=(250, 204, 21, 255))
            dr.text((gx0 + 112, gy0 + 70), "实时总哈夫币", font=f_sm, fill=(148, 163, 184, 255))

            occ = [[None] * 3 for _ in range(3)]
            s_items = f_ag.get("sitems") or [{"name": n, "grade": 6, "w": 1, "h": 1, "value": 1850000} for n in (rmeta.get("safebox_items") or [])]
            for it in s_items:
                iw = max(1, min(3, int(it.get("w", 1)) if isinstance(it, dict) else 1))
                ih = max(1, min(3, int(it.get("h", 1)) if isinstance(it, dict) else 1))
                placed = False
                for r0 in range(3 - ih + 1):
                    for c0 in range(3 - iw + 1):
                        if all(occ[r0 + dr_i][c0 + dc_i] is None for dr_i in range(ih) for dc_i in range(iw)):
                            for dr_i in range(ih):
                                for dc_i in range(iw):
                                    occ[r0 + dr_i][c0 + dc_i] = it
                            ic = (220, 38, 38, 235) if (isinstance(it, dict) and it.get("grade", 5) >= 6) else (217, 119, 6, 225)
                            dr.rounded_rectangle(
                                (gx0 + c0 * csz, gy0 + r0 * csz, gx0 + (c0 + iw) * csz - 3, gy0 + (r0 + ih) * csz - 3),
                                radius=5, fill=ic, outline=(254, 240, 138, 255), width=2,
                            )
                            iname = (it.get("name", "红") if isinstance(it, dict) else str(it))[:2]
                            dr.text((gx0 + c0 * csz + 4, gy0 + r0 * csz + 5), iname, font=f_sm, fill=(255, 255, 255, 255))
                            placed = True
                            break
                    if placed:
                        break
            for r0 in range(3):
                for c0 in range(3):
                    if occ[r0][c0] is None:
                        dr.rounded_rectangle(
                            (gx0 + c0 * csz, gy0 + r0 * csz, gx0 + (c0 + 1) * csz - 3, gy0 + (r0 + 1) * csz - 3),
                            radius=4, fill=(15, 23, 42, 200), outline=(51, 65, 85, 210), width=1,
                        )

            proc.stdin.write(canvas.tobytes())
    finally:
        if proc.stdin:
            proc.stdin.close()
        proc.wait()

    ok = proc.returncode == 0 and os.path.isfile(out_hud_mov)
    if ok:
        print(f"[DeltaSim PostPro v4.0] Rendered 1920x1080 RGBA Esports HUD Overlay ({n_hud_frames} states) -> {out_hud_mov}")
    return ok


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
Title: DeltaSim v4.0 16:9 Pro Esports Broadcast Overlay
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TopActBadge,Microsoft YaHei,28,&H0038BDF8,&H000000FF,&H000F172A,&H96070D14,-1,0,0,0,100,100,1.2,0,3,10,0,7,38,38,32,1
Style: MainCallout,Microsoft YaHei,34,&H00FFFFFF,&H0000FFFF,&H00090D16,&H80000000,-1,0,0,0,100,100,1.0,0,1,3.2,1.5,2,60,60,36,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for item in schedule:
        sh = item["shot"]
        t0_str = fmt_ass_time(item["start_s"])
        t1_str = fmt_ass_time(item["end_s"] - 0.04)
        act = sh.get("act", "DELTA SIM 16:9 OB")
        sub = sh.get("subtitle") or sh.get("commentary") or sh["id"]
        lines.append(f"Dialogue: 2,{t0_str},{t1_str},TopActBadge,,0,0,0,,DELTA SIM // 烽火杯 16:9 OB  ·  {act}\n")
        lines.append(f"Dialogue: 3,{t0_str},{t1_str},MainCallout,,0,0,0,,{{\\fad(120,120)}}{sub}\n")

    os.makedirs(os.path.dirname(os.path.abspath(out_ass_path)), exist_ok=True)
    with open(out_ass_path, "w", encoding="utf-8") as f:
        f.writelines(lines)


def build_video_from_shots_or_demo(schedule, edl, replay, renders_dir, input_video, demo_slate,
                                   audio_wav, ass_path, out_mp4, burn_hud=True, base_map_jpg="", ffmpeg_bin="ffmpeg"):
    fps = int(edl.get("fps", 60))
    tmp_dir = tempfile.mkdtemp(prefix="deltasim_vid4_")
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
                    bg_hex = "0x1a1408" if "red_inspect" in sid else ("0x0b1624" if sh.get("mode") != "1p" else "0x091a18")
                    subprocess.run(
                        [ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"color=c={bg_hex}:s=1920x1080:r={fps}:d={dur:.3f}",
                         "-vf", f"drawgrid=w=120:h=120:t=1:c=0x1e293b@0.45,{flash_filter}",
                         "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p", clip_out],
                        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    clip_paths.append(clip_out)

            if not clip_paths:
                print(
                    f"[DeltaSim PostPro v4.0] Audio & Subtitles ready! No rendered 16:9 clips in '{renders_dir}' yet.\n"
                    "  -> Run Blender render first, or pass `--demo-slate` to test full 1920x1080p60 MP4 mastering."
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

        hud_mov = os.path.join(tmp_dir, "hud_overlay_16x9.mov")
        has_hud = burn_hud and render_16x9_hud_overlay_video(
            schedule, replay, base_map_jpg=base_map_jpg, out_hud_mov=hud_mov, hud_fps=4, ffmpeg_bin=ffmpeg_bin
        )

        grade_vf = (
            "colorbalance=rs=0.05:gs=-0.01:bs=-0.05:rm=-0.03:gm=0.01:bm=0.05:rh=0.07:gh=0.02:bh=-0.04,"
            "eq=contrast=1.06:saturation=1.12,vignette=PI/5"
        )
        os.makedirs(os.path.dirname(os.path.abspath(out_mp4)), exist_ok=True)

        if has_hud:
            fc = f"[0:v]scale=1920:1080,{grade_vf}[bg];[bg][2:v]overlay=0:0:shortest=1[vout]"
            subprocess.run(
                [
                    ffmpeg_bin, "-y",
                    "-i", raw_concat_mp4,
                    "-i", audio_wav,
                    "-i", hud_mov,
                    "-filter_complex", fc,
                    "-map", "[vout]", "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-shortest",
                    out_mp4,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        else:
            ass_escaped = os.path.abspath(ass_path).replace("\\", "/").replace(":", "\\:")
            res = subprocess.run(
                [
                    ffmpeg_bin, "-y", "-i", raw_concat_mp4, "-i", audio_wav,
                    "-vf", f"scale=1920:1080,{grade_vf},ass='{ass_escaped}'",
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-shortest", out_mp4,
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            if res.returncode != 0:
                subprocess.run(
                    [
                        ffmpeg_bin, "-y", "-i", raw_concat_mp4, "-i", audio_wav,
                        "-vf", f"scale=1920:1080,{grade_vf}",
                        "-map", "0:v:0", "-map", "1:a:0",
                        "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-shortest", out_mp4,
                    ],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )

        print(f"[DeltaSim PostPro v4.0] Mastered 16:9 (1920x1080 60fps) Esports Highlight MP4 -> {out_mp4}")
        return True
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description="DeltaSim v4.0 16:9 FFmpeg Audio, 7-Voice Radio Comms & Alpha HUD Post-Production")
    ap.add_argument("--edl", default="replays/gemini_7p_pro_edl.json")
    ap.add_argument("--replay", default="replays/gemini_7p_trial_replay.json")
    ap.add_argument("--map-jpg", default=os.path.join(root_dir, "data", "space_city_base.jpg"))
    ap.add_argument("--renders-dir", default="renders")
    ap.add_argument("--input-video", default="", help="Optional recorded 16:9 WebM/MP4 instead of Blender renders-dir")
    ap.add_argument("--tts", default="auto", choices=["auto", "edge-tts", "sapi", "say", "none"])
    ap.add_argument("--comfy-tts-url", default="", help="Optional local ComfyUI Fish Audio / Breeze TTS HTTP endpoint")
    ap.add_argument("--no-burn-hud", action="store_true", help="Disable Pillow 1920x1080 RGBA Esports HUD overlay burn-in")
    ap.add_argument("--demo-slate", action="store_true", help="Generate 1920x1080p60 preview MP4 with full HUD & audio before Blender frames exist")
    ap.add_argument("--out", default="renders/delta_space_city_pro_16x9.mp4")
    args = ap.parse_args()

    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
    edl = json.load(open(args.edl, encoding="utf-8"))
    replay = json.load(open(args.replay, encoding="utf-8"))

    schedule, total_dur = compute_shot_schedule(edl, replay)
    out_base = os.path.splitext(args.out)[0]
    audio_wav = out_base + "_master_audio.wav"
    ass_path = out_base + "_subtitles.ass"

    synthesize_master_audio_wav(
        schedule, total_dur, audio_wav, tts_mode=args.tts, ffmpeg_bin=ffmpeg_bin, comfy_tts_url=args.comfy_tts_url
    )
    write_esports_ass_subtitles(schedule, replay, ass_path)
    build_video_from_shots_or_demo(
        schedule, edl, replay, args.renders_dir, args.input_video, args.demo_slate,
        audio_wav, ass_path, args.out, burn_hud=(not args.no_burn_hud),
        base_map_jpg=args.map_jpg, ffmpeg_bin=ffmpeg_bin,
    )


if __name__ == "__main__":
    main()
