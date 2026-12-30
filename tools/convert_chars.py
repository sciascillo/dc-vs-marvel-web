#!/usr/bin/env python3
"""Ultimate Fight (Pixi restart) character converter.

Decompiles EVERY character from the extracted Ikemen/MUGEN game into
lazy-loadable web assets:

    assets/chars/<slug>.json            manifest (see README.md for schema)
    assets/chars/<slug>.webp            atlas page 0 (extra pages: <slug>-1.webp, ...)
    assets/chars/<slug>-portrait-small.webp   sprite 9000,0
    assets/chars/<slug>-portrait-big.webp     sprite 9000,1
    assets/roster.json                  3x14 select grid, bosses, arcade order
    conversion-report.json              sizes / missing data / validation
    contact-sheet.webp                  sample sheet (portrait + idle, all 42)

Reuses the SFF v1/v2 sprite decoding (RLE8/RLE5/LZ5/PNG/PCX) from
../../ultimate-fight-js/tools/convert.py and extends it with:
  * .def parsing (info, files, localcoord, palettes)
  * full .air parsing: ALL actions, ticks, flip, blend, scale, angle,
    LoopStart, Clsn1 (attack) / Clsn2 (hurt) boxes with MUGEN
    Default-vs-per-frame semantics
  * .cmd/.cma parsing: command names/inputs + [State -1] command->state map
  * .cns parsing: [Data]/[Size]/[Velocity]/[Movement] stats and a per-
    StateDef move summary (HitDef damage/velocities, Projectile, Helper,
    Explod anims, velocity controllers, ChangeState targets)
  * trimmed + de-duplicated sprites packed into <=4096x4096 atlas pages,
    adaptive WebP encoding (lossless when it fits, else lossy quality
    stepped down) aiming at < 1.5 MB total per character.

Usage:
    python3 tools/convert_chars.py [--only Batman Venom] [--jobs 3]
                                   [--budget-mb 1.5] [--validate-only]

Nothing is published by this script; it only writes local files.
"""
import argparse, hashlib, importlib.util, io, json, os, re, sys, time
from concurrent.futures import ProcessPoolExecutor, as_completed

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))          # dc-vs-marvel-web/
GAME = os.path.join(ROOT, "work/extracted/DC vs. Marvel  IKENB")
OUT = os.path.abspath(os.path.join(HERE, ".."))                  # ultimate-fight-pixi/
CHARS_OUT = os.path.join(OUT, "assets", "chars")
PAGE = 4096          # max atlas page dimension (safe WebGL texture size)
MAX_SPRITE = 1024    # giant FX sprites are downscaled to this, srcScale recorded
STANDARD_ACTIONS = [0, 5, 6, 10, 11, 12, 20, 21, 40, 41, 42, 43, 44, 45, 46, 47,
                    100, 101, 105, 106, 120, 130, 131, 132, 140, 150, 151, 152,
                    170, 175, 180, 181, 190, 191, 195, 200, 210, 220, 230, 240,
                    250, 400, 410, 420, 430, 440, 450, 600, 610, 620, 630, 640,
                    650, 5000, 5001, 5010, 5011, 5012, 5020, 5021, 5022, 5030,
                    5035, 5040, 5050, 5060, 5070, 5080, 5090, 5100, 5110, 5120,
                    5130, 5140, 5150, 5160, 5170, 5180, 5200, 5210, 5220, 5230,
                    5240, 5250, 5260, 5270, 5280, 5290, 5300]

# ---------------------------------------------------------------- reuse SFF
def _load_base_convert():
    cands = [os.environ.get("UF_CONVERT_PY", ""),
             os.path.join(ROOT, "ultimate-fight-js", "tools", "convert.py"),
             os.path.join(ROOT, "repo", "tools", "convert.py")]
    for p in cands:
        if p and os.path.exists(p):
            spec = importlib.util.spec_from_file_location("uf_base_convert", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise SystemExit("base convert.py not found (set UF_CONVERT_PY)")

BASE = _load_base_convert()

try:
    import numpy as _np
except Exception:  # pragma: no cover
    _np = None

class FastSFF(BASE.SFF):
    """SFF v2 with numpy palette expansion (base putdata() is slow on MP sprites)."""
    def _indexed(self, px, hd):
        if _np is None:
            return super()._indexed(px, hd)
        pal = self.palettes[hd["pal"]][3] if hd["pal"] < len(self.palettes) else [(0, 0, 0, 0)] * 256
        lut = getattr(self, "_luts", None)
        if lut is None:
            lut = self._luts = {}
        if hd["pal"] not in lut:
            arr = _np.zeros((256, 4), dtype=_np.uint8)
            arr[:len(pal)] = _np.array(pal[:256], dtype=_np.uint8)
            lut[hd["pal"]] = arr
        idx = _np.frombuffer(px[:hd["w"] * hd["h"]], dtype=_np.uint8)
        if idx.size < hd["w"] * hd["h"]:
            idx = _np.pad(idx, (0, hd["w"] * hd["h"] - idx.size))
        rgba = lut[hd["pal"]][idx].reshape(hd["h"], hd["w"], 4)
        return Image.fromarray(rgba, "RGBA")

def open_sff(path):
    with open(path, "rb") as f:
        head = f.read(16)
    return BASE.SFFv1(path) if head[15] == 1 else FastSFF(path)

# ---------------------------------------------------------------- text utils
def read_text(path):
    with open(path, errors="ignore") as f:
        return f.read()

def strip_comment(line):
    """Remove MUGEN ';' comment, respecting double quotes."""
    in_q = False
    for i, ch in enumerate(line):
        if ch == '"':
            in_q = not in_q
        elif ch == ";" and not in_q:
            return line[:i]
    return line

def parse_ini_sections(text):
    """[(section_name, [(key_lower, key, value), ...], preceding_comment), ...]"""
    sections, cur, comment = [], None, ""
    for raw in text.splitlines():
        line = strip_comment(raw).strip()
        if not line:
            # keep last meaningful comment only if it directly precedes a section
            c = raw.strip()
            if c.startswith(";") and c.strip("; -="):
                comment = c.strip("; ").strip()
            continue
        m = re.match(r"\[(.+?)\]\s*$", line)
        if m:
            cur = (m.group(1).strip(), [], comment)
            sections.append(cur)
            comment = ""
            continue
        if cur is not None and "=" in line:
            k, v = line.split("=", 1)
            cur[1].append((k.strip().lower(), k.strip(), v.strip()))
    return sections

def num(v):
    """Parse '12', '-3.5', '1,2' -> int/float/[..]; expressions stay raw strings."""
    if v is None:
        return None
    s = str(v).strip().strip('"')
    parts = [p.strip() for p in s.split(",")]
    out = []
    for p in parts:
        try:
            out.append(int(p))
            continue
        except ValueError:
            pass
        try:
            out.append(float(p))
            continue
        except ValueError:
            return s
    return out[0] if len(out) == 1 else out

def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

# ---------------------------------------------------------------- .def
def parse_def(path):
    info, files, palettes, keymap, arcade = {}, {}, [], {}, {}
    for sec, kv, _c in parse_ini_sections(read_text(path)):
        low = sec.lower()
        if low == "info":
            for kl, _k, v in kv:
                info[kl] = v.strip('"')
        elif low == "files":
            for kl, _k, v in kv:
                m = re.fullmatch(r"pal(\d+)", kl)
                if m:
                    palettes.append({"slot": int(m.group(1)), "file": v.strip('"')})
                else:
                    files[kl] = v.strip('"')
        elif low == "palette keymap":
            for kl, _k, v in kv:
                keymap[kl] = num(v)
        elif low == "arcade":
            for kl, _k, v in kv:
                arcade[kl] = v.strip('"')
    palettes.sort(key=lambda p: p["slot"])
    lc = info.get("localcoord")
    localcoord = num(lc) if lc else [320, 240]   # MUGEN 1.0 default
    if isinstance(localcoord, (int, float)):
        localcoord = [localcoord, 240]
    defaults = [int(x) for x in re.findall(r"\d+", info.get("pal.defaults", ""))]
    return {"info": info, "files": files, "palettes": palettes,
            "paletteDefaults": defaults, "paletteKeymap": keymap,
            "localcoord": localcoord, "localcoordExplicit": bool(lc),
            "arcade": arcade}

def resolve_file(folder_dir, name):
    """Case-insensitive resolve of a def-referenced file inside the char folder."""
    if not name:
        return None
    name = name.replace("\\", "/").split("/")[-1]
    p = os.path.join(folder_dir, name)
    if os.path.exists(p):
        return p
    low = {f.lower(): f for f in os.listdir(folder_dir)}
    return os.path.join(folder_dir, low[name.lower()]) if name.lower() in low else None

# ---------------------------------------------------------------- .air
def parse_air(path):
    """ALL actions. Frame: grp,num,ox,oy,ticks,flip,blend[,sx,sy[,angle]].
    Clsn1=attack boxes, Clsn2=hurt boxes; *Default persists for the action,
    a plain Clsn block applies to the next frame only (MUGEN semantics)."""
    actions, cur, duplicates, skip = {}, None, [], False
    default = {1: [], 2: []}
    pending = {1: None, 2: None}     # boxes for next frame only
    collecting = None                # (kind, is_default, [boxes])
    for raw in read_text(path).splitlines():
        line = strip_comment(raw).strip()
        if not line:
            continue
        m = re.match(r"\[Begin Action (-?\d+)\]", line, re.I)
        if m:
            cur = int(m.group(1))
            # Duplicate [Begin Action] ids exist (e.g. SpiderWoman action 0
            # redefined later as a -1,-1 placeholder): first definition wins.
            skip = cur in actions
            if skip:
                duplicates.append(cur)
            else:
                actions[cur] = {"loopStart": None, "frames": []}
            default = {1: [], 2: []}
            pending = {1: None, 2: None}
            collecting = None
            continue
        if cur is None or skip:
            continue
        if line.lower().startswith("loopstart"):
            actions[cur]["loopStart"] = len(actions[cur]["frames"])
            continue
        m = re.match(r"Clsn([12])(Default)?\s*:\s*(\d+)", line, re.I)
        if m:
            if collecting is not None:  # flush previous block (Clsn1 then Clsn2)
                kind, is_def, boxes = collecting
                if is_def:
                    default[kind] = boxes
                else:
                    pending[kind] = boxes
            collecting = [int(m.group(1)), bool(m.group(2)), []]
            continue
        m = re.match(r"Clsn([12])\[\d+\]\s*=\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)", line, re.I)
        if m and collecting is not None:
            x1, y1, x2, y2 = (float(m.group(i)) for i in range(2, 6))
            box = [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]
            box = [int(b) if b == int(b) else b for b in box]
            collecting[2].append(box)
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 5 and re.fullmatch(r"-?\d+", parts[0]) and re.fullmatch(r"-?\d+", parts[1]):
            if collecting is not None:
                kind, is_def, boxes = collecting
                if is_def:
                    default[kind] = boxes
                else:
                    pending[kind] = boxes
                collecting = None
            try:
                grp, num_, ox, oy, ticks = (int(float(parts[i])) for i in range(5))
            except ValueError:
                continue
            flip = parts[5].upper() if len(parts) > 5 else ""
            frame = {"s": [grp, num_], "t": ticks}
            if ox:
                frame["ox"] = ox
            if oy:
                frame["oy"] = oy
            if "H" in flip:
                frame["fh"] = True
            if "V" in flip:
                frame["fv"] = True
            if len(parts) > 6 and parts[6]:
                frame["blend"] = parts[6].upper()
            if len(parts) > 8 and (parts[7] or parts[8]):
                try:
                    sx, sy = float(parts[7] or 1), float(parts[8] or 1)
                    if (sx, sy) != (1.0, 1.0):
                        frame["scale"] = [sx, sy]
                except ValueError:
                    pass
            if len(parts) > 9 and parts[9]:
                try:
                    ang = float(parts[9])
                    if ang:
                        frame["angle"] = ang
                except ValueError:
                    pass
            for kind, key in ((1, "c1"), (2, "c2")):
                boxes = pending[kind] if pending[kind] is not None else default[kind]
                if boxes:
                    frame[key] = [list(b) for b in boxes]
            pending = {1: None, 2: None}
            actions[cur]["frames"].append(frame)
    actions["_duplicates"] = duplicates
    return actions

# ---------------------------------------------------------------- .cmd/.cma
def parse_cmd(path):
    commands, order, cmd_states = {}, [], []
    for sec, kv, comment in parse_ini_sections(read_text(path)):
        low = sec.lower()
        d = {}
        for kl, _k, v in kv:
            d.setdefault(kl, []).append(v)
        if low == "command":
            name = (d.get("name", [""])[0]).strip('"')
            if not name:
                continue
            if name not in commands:
                commands[name] = {"name": name, "inputs": []}
                order.append(name)
            entry = {"command": d.get("command", [""])[0]}
            if "time" in d:
                entry["time"] = num(d["time"][0])
            if "buffer.time" in d:
                entry["bufferTime"] = num(d["buffer.time"][0])
            commands[name]["inputs"].append(entry)
        elif re.match(r"state\s+-1\b", low):
            label = sec.split(",", 1)[1].strip() if "," in sec else comment
            trig = [v for kl, _k, v in kv if kl.startswith("trigger")]
            cmd_names = []
            for t in trig:
                for cn in re.findall(r'command\s*=\s*"([^"]+)"', t, re.I):
                    if cn not in cmd_names:
                        cmd_names.append(cn)
            entry = {"label": label, "commands": cmd_names,
                     "type": d.get("type", [None])[0]}
            if "value" in d:
                entry["state"] = num(d["value"][0])
            if trig:
                entry["triggers"] = trig
            cmd_states.append(entry)
    return [commands[n] for n in order], cmd_states

# ---------------------------------------------------------------- .cns
STAT_SECTIONS = {"data": "data", "size": "size", "velocity": "velocity", "movement": "movement"}
HITDEF_KEYS = ["attr", "hitflag", "guardflag", "animtype", "damage", "getpower",
               "givepower", "pausetime", "guard.pausetime", "sparkno", "sparkxy",
               "ground.type", "air.type", "ground.slidetime", "ground.hittime",
               "air.hittime", "guard.hittime", "ground.velocity", "air.velocity",
               "guard.velocity", "airguard.velocity", "fall", "juggle", "priority",
               "p1stateno", "p2stateno", "forcestand", "hitonce", "numhits"]
PROJ_KEYS = ["projid", "projanim", "projhitanim", "offset", "velocity", "accel",
             "attr", "damage", "hitflag", "guardflag", "animtype", "pausetime",
             "sparkno", "projscale", "projremovetime", "ground.velocity",
             "air.velocity", "guard.velocity", "fall", "juggle"]
HELPER_KEYS = ["name", "stateno", "id", "pos", "postype", "facing", "helpertype", "size.xscale", "size.yscale"]
VEL_TYPES = {"velset", "veladd", "velmul", "posset", "posadd", "gravity"}

def parse_cns(paths):
    """Stats from the first file that defines them; move summary from all files."""
    stats, moves, seen = {}, [], {}
    for path in paths:
        if not path or not os.path.exists(path):
            continue
        src = os.path.basename(path)
        cur_move, cur_ctrl = None, None
        for sec, kv, comment in parse_ini_sections(read_text(path)):
            low = sec.lower()
            if low in STAT_SECTIONS and STAT_SECTIONS[low] not in stats:
                stats[STAT_SECTIONS[low]] = {kl: num(v) for kl, _k, v in kv}
                cur_move = cur_ctrl = None
                continue
            m = re.match(r"statedef\s+(-?\d+)", low)
            if m:
                d = {kl: v for kl, _k, v in kv}
                cur_move = {"id": int(m.group(1)), "src": src}
                if comment:
                    cur_move["label"] = comment
                for k in ("type", "movetype", "physics"):
                    if k in d:
                        cur_move[k] = d[k]
                for k in ("anim", "velset", "ctrl", "sprpriority", "poweradd", "juggle"):
                    if k in d:
                        cur_move[k] = num(d[k])
                if cur_move["id"] in seen:
                    cur_move["duplicateOf"] = seen[cur_move["id"]]
                else:
                    seen[cur_move["id"]] = src
                moves.append(cur_move)
                cur_ctrl = None
                continue
            m = re.match(r"state\s+(-?\d+)\s*(?:,\s*(.*))?$", sec, re.I)
            if m and int(m.group(1)) != -1:
                sid = int(m.group(1))
                # attach to the most recent statedef with this id, else a stub
                target = None
                for mv in reversed(moves):
                    if mv["id"] == sid:
                        target = mv
                        break
                if target is None:
                    target = {"id": sid, "src": src, "implicit": True}
                    moves.append(target)
                d = {}
                for kl, _k, v in kv:
                    d.setdefault(kl, v)
                ctype = (d.get("type") or "").strip().lower()
                if not ctype:
                    continue
                if ctype == "hitdef":
                    hd = {k: num(d[k]) for k in HITDEF_KEYS if k in d}
                    target.setdefault("hitdefs", []).append(hd)
                elif ctype == "projectile":
                    target.setdefault("projectiles", []).append(
                        {k: num(d[k]) for k in PROJ_KEYS if k in d})
                elif ctype == "helper":
                    target.setdefault("helpers", []).append(
                        {k: num(d[k]) for k in HELPER_KEYS if k in d})
                elif ctype == "explod":
                    anim = num(d.get("anim", ""))
                    lst = target.setdefault("explodAnims", [])
                    if anim not in lst:
                        lst.append(anim)
                elif ctype in VEL_TYPES:
                    v = {"type": ctype}
                    for k in ("x", "y"):
                        if k in d:
                            v[k] = num(d[k])
                    target.setdefault("velocities", []).append(v)
                elif ctype in ("changestate", "selfstate", "targetstate"):
                    val = num(d.get("value", ""))
                    lst = target.setdefault("changeStates", [])
                    if val not in lst:
                        lst.append(val)
                elif ctype == "changeanim":
                    val = num(d.get("value", ""))
                    lst = target.setdefault("changeAnims", [])
                    if val not in lst:
                        lst.append(val)
                elif ctype == "poweradd":
                    target.setdefault("powerAdds", []).append(num(d.get("value", "")))
            else:
                cur_move = cur_ctrl = None
    return stats, moves

# ---------------------------------------------------------------- atlas
def pack_pages(items, page=PAGE):
    """Skyline-pack (key, image) into <=page x page pages.
    Returns (pages, placed) with placed: key -> [page, x, y, w, h]."""
    items = sorted(items, key=lambda kv: (-kv[1].height, -kv[1].width))
    placed = {}
    skylines = []  # per page: list of [x, y, width] segments covering [0,page)
    for key, img in items:
        w, h = img.width + 1, img.height + 1  # 1px padding against bleeding
        best = None  # (y, waste, page_idx, x)
        for pi, sky in enumerate(skylines):
            # candidate x positions: every segment start
            for si in range(len(sky)):
                x = sky[si][0]
                if x + w > page:
                    continue
                y, covered, waste = 0, 0, 0
                for seg in sky[si:]:
                    if covered >= w:
                        break
                    y = max(y, seg[1])
                    take = min(seg[2], w - covered)
                    waste += take * 0  # y-max dominates; keep simple
                    covered += take
                if covered < w or y + h > page:
                    continue
                cand = (y, pi, x)
                if best is None or cand < best:
                    best = cand
        if best is None:
            skylines.append([[0, 0, page]])
            pi = len(skylines) - 1
            x = y = 0
        else:
            y, pi, x = best
        placed[key] = [pi, x, y, img.width, img.height]
        # raise skyline over [x, x+w) to y+h, splitting segments
        sky, new_sky = skylines[pi], []
        for seg_x, seg_y, seg_w in sky:
            seg_end = seg_x + seg_w
            if seg_end <= x or seg_x >= x + w:
                new_sky.append([seg_x, seg_y, seg_w])
                continue
            if seg_x < x:
                new_sky.append([seg_x, seg_y, x - seg_x])
            if seg_end > x + w:
                new_sky.append([x + w, seg_y, seg_end - (x + w)])
        new_sky.append([x, y + h, w])
        new_sky.sort(key=lambda seg: seg[0])
        merged = []
        for seg in new_sky:
            if merged and merged[-1][1] == seg[1] and merged[-1][0] + merged[-1][2] == seg[0]:
                merged[-1][2] += seg[2]
            else:
                merged.append(list(seg))
        skylines[pi] = merged
    pages = []
    for pi in range(len(skylines)):
        rects = [r for r in placed.values() if r[0] == pi]
        width = max((r[1] + r[3] for r in rects), default=1)
        height = max((r[2] + r[4] for r in rects), default=1)
        pages.append(Image.new("RGBA", (width, height), (0, 0, 0, 0)))
    img_by_key = dict(items)
    for key, (pi, x, y, w, h) in placed.items():
        pages[pi].paste(img_by_key[key], (x, y))
    return pages, placed

def _encode_once(pages, label, kw, fmt="WEBP"):
    encoded = []
    for p in pages:
        buf = io.BytesIO()
        p.save(buf, fmt, **kw)
        encoded.append(buf.getvalue())
    return sum(len(b) for b in encoded), label, encoded, fmt.lower()

def encode_pages(pages, slug, atlas_budget, q_floor=58):
    """Adaptive encode: lossless when small, else lossy quality searched in
    <=4 encodes (start q84, jump by size ratio; floor q58).
    Returns (total, label, encoded_bytes_list, ext)."""
    import math
    area = sum(p.width * p.height for p in pages)
    best = None
    if area <= 3_500_000:
        best = _encode_once(pages, "webp-lossless", dict(lossless=True, method=4))
        if best[0] <= atlas_budget:
            if area <= 2_000_000:  # PNG only plausibly wins here
                png = _encode_once(pages, "png", dict(compress_level=6), "PNG")
                if png[0] < best[0]:
                    best = png
            return best
    q = 84
    for _ in range(4):
        res = _encode_once(pages, f"webp-q{q}",
                           dict(quality=q, method=4, alpha_quality=85))
        if best is None or res[0] < best[0]:
            best = res
        if res[0] <= atlas_budget:
            if res[0] < 0.68 * atlas_budget and q < 90:
                up = _encode_once(pages, f"webp-q{q + 8}",
                                  dict(quality=q + 8, method=4, alpha_quality=85))
                if up[0] <= atlas_budget:
                    best = up
            break
        if q <= q_floor:
            break
        q = max(q_floor, q - max(6, int(30 * math.log(res[0] / atlas_budget))))
    return best

def name_pages(slug, encoded, ext):
    return [(f"{slug}.{ext}" if i == 0 else f"{slug}-{i}.{ext}", data)
            for i, data in enumerate(encoded)]

def save_portrait(sff, grp, num_, path):
    spr = sff.sprite(grp, num_)
    if not spr:
        return None
    img, ax, ay = spr
    orig = [img.width, img.height]
    idx = sff.by_key.get((grp, num_))
    if idx is not None:
        hd = sff.headers[idx]
        if hd.get("w") and hd.get("h"):
            orig = [hd["w"], hd["h"]]
            # sprite() trimmed transparency; restore original canvas/axis
            if orig != [img.width, img.height]:
                canvas = Image.new("RGBA", tuple(orig), (0, 0, 0, 0))
                canvas.paste(img, (hd["ax"] - ax, hd["ay"] - ay))
                img, ax, ay = canvas, hd["ax"], hd["ay"]
    buf = io.BytesIO()
    img.save(buf, "WEBP", lossless=True, method=4)
    data, enc = buf.getvalue(), "webp-lossless"
    if len(data) > 140_000:
        buf = io.BytesIO()
        img.save(buf, "WEBP", quality=88, method=4, alpha_quality=95)
        if len(buf.getvalue()) < len(data):
            data, enc = buf.getvalue(), "webp-q88"
    with open(path, "wb") as f:
        f.write(data)
    return {"file": os.path.basename(path), "w": img.width, "h": img.height,
            "axis": [ax, ay], "origSize": orig, "bytes": len(data), "encoding": enc}

# ---------------------------------------------------------------- one char
def convert_char(job):
    folder, side, boss, budget = job
    t0 = time.time()
    slug = slugify(folder)
    cdir = os.path.join(GAME, "chars", folder)
    def_path = resolve_file(cdir, folder + ".def")
    if not def_path:
        defs = [f for f in os.listdir(cdir) if f.lower().endswith(".def")
                and "intro" not in f.lower() and "ending" not in f.lower()]
        def_path = os.path.join(cdir, defs[0]) if defs else None
    dinfo = parse_def(def_path)
    files = dinfo["files"]
    sff_path = resolve_file(cdir, files.get("sprite"))
    air_path = resolve_file(cdir, files.get("anim"))
    cmd_path = resolve_file(cdir, files.get("cmd"))
    cns_main = resolve_file(cdir, files.get("cns") or files.get("st"))
    st_paths, seen_paths = [], set()
    for key in ["cns", "st"] + [f"st{i}" for i in range(1, 16)]:
        p = resolve_file(cdir, files.get(key))
        if p and p not in seen_paths and "common" not in os.path.basename(p).lower():
            st_paths.append(p)
            seen_paths.add(p)

    sff = open_sff(sff_path)
    actions = parse_air(air_path)
    duplicate_actions = actions.pop("_duplicates", [])
    commands, cmd_states = parse_cmd(cmd_path) if cmd_path else ([], [])
    stats, moves = parse_cns(st_paths)

    # collect every sprite referenced by ANY action (+ portraits handled apart)
    needed_keys = sorted({tuple(fr["s"]) for a in actions.values() for fr in a["frames"]})
    images, axes, missing, downscaled = {}, {}, [], {}
    hash_to_key = {}
    alias = {}   # (grp,num) -> canonical (grp,num) actually packed
    for key in needed_keys:
        spr = sff.sprite(*key)
        if not spr:
            missing.append(list(key))
            continue
        img, ax, ay = spr
        if img.width > MAX_SPRITE or img.height > MAX_SPRITE:
            scale = MAX_SPRITE / max(img.width, img.height)
            nw, nh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
            img = img.resize((nw, nh), Image.LANCZOS)
            ax, ay = round(ax * scale), round(ay * scale)
            downscaled[key] = round(1 / scale, 4)
        h = hashlib.md5(img.tobytes() + str(img.size).encode()).hexdigest()
        if h in hash_to_key:
            alias[key] = hash_to_key[h]
            axes[key] = (ax, ay)  # axis may differ per alias; keep own
            continue
        hash_to_key[h] = key
        alias[key] = key
        images[key] = img
        axes[key] = (ax, ay)

    # Reserve room for the actual JSON (animations+commands+moves vary
    # 170-520KB per char) + portraits inside the per-char budget.
    n_frames = sum(len(a["frames"]) for a in actions.values())
    json_est = (12000 + n_frames * 48
                + len(json.dumps(actions, separators=(",", ":")))
                + len(json.dumps([commands, cmd_states, moves, stats],
                                 separators=(",", ":"))))
    atlas_budget = max(300_000, budget - json_est - 15_000)
    orig_images = images
    pages, placed = pack_pages(list(orig_images.items()))
    total_enc, enc_label, encoded, ext = encode_pages(pages, slug, atlas_budget)
    global_scale = 1.0
    if total_enc > atlas_budget:
        # Oversized char (huge FX area): shrink sprites rather than crush
        # quality below q58. Engine multiplies display size by srcScale.
        # Each ladder step scales from the ORIGINAL images (not cumulative).
        for scale in (0.85, 0.75, 0.65, 0.55, 0.47, 0.40, 0.34, 0.29):
            scaled = {k: im.resize((max(1, round(im.width * scale)),
                                     max(1, round(im.height * scale))),
                                    Image.LANCZOS)
                      for k, im in orig_images.items()}
            spages, splaced = pack_pages(list(scaled.items()))
            stotal, slabel, sencoded, sext = encode_pages(
                spages, slug, atlas_budget, q_floor=52 if scale <= 0.47 else 58)
            if stotal < total_enc:
                total_enc, enc_label, encoded, ext = stotal, slabel, sencoded, sext
                pages, placed, global_scale = spages, splaced, scale
            if total_enc <= atlas_budget:
                break
    encoded = [(name, data, enc_label) for name, data in name_pages(slug, encoded, ext)]
    os.makedirs(CHARS_OUT, exist_ok=True)
    # remove stale pages of this char from previous runs
    for f in os.listdir(CHARS_OUT):
        if re.fullmatch(rf"{re.escape(slug)}(-\d+)?\.(webp|png)", f):
            os.remove(os.path.join(CHARS_OUT, f))
    page_meta = []
    for i, (name, data, enc) in enumerate(encoded):
        with open(os.path.join(CHARS_OUT, name), "wb") as f:
            f.write(data)
        page_meta.append({"file": name, "w": pages[i].width, "h": pages[i].height,
                          "bytes": len(data), "encoding": enc})

    portraits = {}
    for label, (g, n) in (("small", (9000, 0)), ("big", (9000, 1))):
        portraits[label] = save_portrait(
            sff, g, n, os.path.join(CHARS_OUT, f"{slug}-portrait-{label}.webp"))

    anims = {}
    for aid in sorted(actions):
        a = actions[aid]
        frames = []
        for fr in a["frames"]:
            key = tuple(fr["s"])
            out = dict(fr)
            if key in alias:
                out["r"] = placed[alias[key]]
                out["ax"] = round(axes[key][0] * global_scale)
                out["ay"] = round(axes[key][1] * global_scale)
                src = downscaled.get(key, 1.0) / global_scale
                if src != 1.0:
                    out["srcScale"] = round(src, 4)
            else:
                out["r"] = None
            frames.append(out)
        entry = {"frames": frames}
        if a["loopStart"] is not None:
            entry["loopStart"] = a["loopStart"]
        anims[str(aid)] = entry

    info = dinfo["info"]
    manifest = {
        "schema": 1,
        "id": slug,
        "folder": folder,
        "name": info.get("name", folder),
        "displayName": info.get("displayname", info.get("name", folder)),
        "author": info.get("author"),
        "versionDate": info.get("versiondate"),
        "mugenVersion": info.get("mugenversion"),
        "side": side,
        "boss": bool(boss),
        "localcoord": dinfo["localcoord"],
        "localcoordExplicit": dinfo["localcoordExplicit"],
        "files": files,
        "palettes": dinfo["palettes"],
        "paletteDefaults": dinfo["paletteDefaults"],
        "paletteKeymap": dinfo["paletteKeymap"],
        "sff": {"version": getattr(sff, "ver", 1), "sprites": len(sff.headers),
                "palettes": len(getattr(sff, "palettes", []))},
        "stats": stats,
        "atlas": {"pages": page_meta, "pageSize": PAGE,
                  "uniqueSprites": len(images),
                  "referencedSprites": len(needed_keys),
                  "dedupedSprites": len(needed_keys) - len(missing) - len(images),
                  "downscaledSprites": len(downscaled), "spriteScale": global_scale},
        "portraits": portraits,
        "animations": anims,
        "commands": commands,
        "commandStates": cmd_states,
        "moves": moves,
        "missing": {
            "sprites": missing,
            "duplicateActions": duplicate_actions,
            "standardActions": [a for a in STANDARD_ACTIONS
                                if str(a) not in anims or not anims[str(a)]["frames"]],
        },
    }
    json_path = os.path.join(CHARS_OUT, slug + ".json")
    with open(json_path, "w") as f:
        json.dump(manifest, f, separators=(",", ":"), ensure_ascii=False)
    total = (sum(p["bytes"] for p in page_meta) + os.path.getsize(json_path)
             + sum(p["bytes"] for p in portraits.values() if p))
    return {"id": slug, "folder": folder, "displayName": manifest["displayName"],
            "side": side, "boss": bool(boss),
            "actions": len(anims),
            "frames": sum(len(a["frames"]) for a in anims.values()),
            "idleFrames": len(anims.get("0", {}).get("frames", [])),
            "uniqueSprites": len(images), "missingSprites": len(missing),
            "missingStandardActions": manifest["missing"]["standardActions"],
            "pages": len(page_meta),
            "encoding": page_meta[0]["encoding"] if page_meta else None,
            "atlasBytes": sum(p["bytes"] for p in page_meta),
            "jsonBytes": os.path.getsize(json_path),
            "portraitBytes": sum(p["bytes"] for p in portraits.values() if p),
            "totalBytes": total, "overBudget": total > budget,
            "commands": len(commands), "moves": len(moves),
            "seconds": round(time.time() - t0, 1)}

# ---------------------------------------------------------------- roster
def parse_select():
    path = os.path.join(GAME, "data", "select.def")
    entries, options, section = [], {}, None
    for raw in read_text(path).splitlines():
        line = strip_comment(raw).strip()
        if not line:
            continue
        m = re.match(r"\[(.+?)\]", line)
        if m:
            section = m.group(1).strip().lower()
            continue
        if section == "characters":
            parts = [p.strip() for p in line.split(",")]
            entry = {"folder": parts[0]}
            for p in parts[1:]:
                if "=" in p:
                    k, v = [x.strip() for x in p.split("=", 1)]
                    entry[k.lower()] = v
                elif p:
                    entry["stage"] = p
            entries.append(entry)
        elif section == "options" and "=" in line:
            k, v = [x.strip() for x in line.split("=", 1)]
            options[k.lower()] = [int(x) for x in re.findall(r"-?\d+", v)]
    chars_dir = os.path.join(GAME, "chars")
    folders = {f.lower(): f for f in os.listdir(chars_dir)}
    roster = []
    for i, e in enumerate(entries):
        row, col = divmod(i, 14)
        folder = folders.get(e["folder"].lower(), e["folder"])
        roster.append({
            "index": i, "row": row, "col": col,
            "side": "DC" if col < 7 else "Marvel",
            "folder": folder, "id": slugify(folder),
            "boss": e.get("boss", "0") not in ("0", "", "false"),
            "order": int(e.get("order", 1)),
            "stage": e.get("stage"),
            "manifest": f"assets/chars/{slugify(folder)}.json",
            "portraitSmall": f"assets/chars/{slugify(folder)}-portrait-small.webp",
            "portraitBig": f"assets/chars/{slugify(folder)}-portrait-big.webp",
        })
    arcade_order = {}
    for r in roster:
        arcade_order.setdefault(str(r["order"]), []).append(r["id"])
    return {"schema": 1, "grid": {"rows": 3, "cols": 14, "dcCols": [0, 6],
                                  "marvelCols": [7, 13]},
            "characters": roster,
            "bosses": [r["id"] for r in roster if r["boss"]],
            "arcade": {"maxMatches": options.get("arcade.maxmatches"),
                       "teamMaxMatches": options.get("team.maxmatches"),
                       "order": arcade_order}}

# ---------------------------------------------------------------- validate
def validate(roster, budget):
    problems, rows = [], []
    if len(roster["characters"]) != 42:
        problems.append(f"roster has {len(roster['characters'])} chars, expected 42")
    for r in roster["characters"]:
        slug = r["id"]
        jp = os.path.join(CHARS_OUT, slug + ".json")
        if not os.path.exists(jp):
            problems.append(f"{slug}: manifest missing")
            continue
        try:
            m = json.load(open(jp))
        except Exception as e:
            problems.append(f"{slug}: JSON invalid: {e}")
            continue
        total = os.path.getsize(jp)
        for page in m["atlas"]["pages"]:
            p = os.path.join(CHARS_OUT, page["file"])
            if not os.path.exists(p):
                problems.append(f"{slug}: atlas page {page['file']} missing")
                continue
            total += os.path.getsize(p)
            with Image.open(p) as im:
                if list(im.size) != [page["w"], page["h"]]:
                    problems.append(f"{slug}: page {page['file']} size {im.size} != manifest")
                if max(im.size) > PAGE:
                    problems.append(f"{slug}: page {page['file']} exceeds {PAGE}px")
        idle = m["animations"].get("0", {}).get("frames", [])
        if not idle or not any(f.get("r") for f in idle):
            problems.append(f"{slug}: idle action 0 has no drawable frames")
        for label in ("small", "big"):
            port = m["portraits"].get(label)
            if not port:
                problems.append(f"{slug}: portrait {label} (9000,{0 if label=='small' else 1}) missing")
            else:
                p = os.path.join(CHARS_OUT, port["file"])
                if not os.path.exists(p):
                    problems.append(f"{slug}: portrait file {port['file']} missing")
                else:
                    total += os.path.getsize(p)
        # every frame rect inside its page
        for aid, a in m["animations"].items():
            for f in a["frames"]:
                if f.get("r"):
                    pg, x, y, w, h = f["r"]
                    pm = m["atlas"]["pages"][pg]
                    if x + w > pm["w"] or y + h > pm["h"]:
                        problems.append(f"{slug}: action {aid} rect out of page")
                        break
        rows.append({"id": slug, "totalBytes": total,
                     "actions": len(m["animations"]),
                     "idleFrames": len(idle),
                     "missingSprites": len(m["missing"]["sprites"]),
                     "missingStandardActions": m["missing"]["standardActions"],
                     "overBudget": total > budget})
    return problems, rows

def contact_sheet(roster):
    """Sample sheet: big portrait + first idle frame + name, all 42."""
    cols, cw, ch = 7, 230, 300
    rows = (len(roster["characters"]) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * cw, rows * ch), (24, 24, 32, 255))
    draw = ImageDraw.Draw(sheet)
    for i, r in enumerate(roster["characters"]):
        x0, y0 = (i % cols) * cw, (i // cols) * ch
        slug = r["id"]
        try:
            m = json.load(open(os.path.join(CHARS_OUT, slug + ".json")))
        except Exception:
            continue
        # portrait big (top-left), idle frame (bottom, axis at floor line)
        port = m["portraits"].get("big") or m["portraits"].get("small")
        if port:
            p = os.path.join(CHARS_OUT, port["file"])
            if os.path.exists(p):
                im = Image.open(p).convert("RGBA")
                im.thumbnail((cw - 16, 150), Image.LANCZOS)
                sheet.alpha_composite(im, (x0 + (cw - im.width) // 2, y0 + 22))
        idle = [f for f in m["animations"].get("0", {}).get("frames", []) if f.get("r")]
        if idle:
            f = idle[len(idle) // 2]
            pg, x, y, w, h = f["r"]
            page = Image.open(os.path.join(CHARS_OUT, m["atlas"]["pages"][pg]["file"])).convert("RGBA")
            spr = page.crop((x, y, x + w, y + h))
            src = f.get("srcScale", 1.0)
            scale = min(1.0, (ch - 190) / max(1, spr.height * src),
                        (cw - 16) / max(1, spr.width * src)) * src
            if scale != 1:
                spr = spr.resize((max(1, int(spr.width * scale)), max(1, int(spr.height * scale))),
                                 Image.NEAREST)
            sheet.alpha_composite(spr, (x0 + cw // 2 - int(f["ax"] * scale),
                                        y0 + ch - 8 - int(f["ay"] * scale)))
        draw.text((x0 + 6, y0 + 4), f"{r['row']},{r['col']} {m['displayName']}",
                  fill=(255, 255, 255, 255))
        draw.rectangle([x0, y0, x0 + cw - 1, y0 + ch - 1], outline=(70, 70, 90, 255))
    path = os.path.join(OUT, "contact-sheet.webp")
    sheet.convert("RGB").save(path, "WEBP", quality=86, method=4)
    return path

# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="folder names to convert (default: all 42)")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--budget-mb", type=float, default=1.5)
    ap.add_argument("--validate-only", action="store_true")
    args = ap.parse_args()
    budget = int(args.budget_mb * 1_000_000)
    roster = parse_select()
    os.makedirs(os.path.join(OUT, "assets"), exist_ok=True)
    # enrich roster with display names from manifests when available later
    results = []
    if not args.validate_only:
        jobs = [(r["folder"], r["side"], r["boss"], budget)
                for r in roster["characters"]
                if not args.only or r["folder"] in args.only]
        print(f"converting {len(jobs)} chars, budget {budget/1e6:.2f}MB/char, jobs={args.jobs}")
        if args.jobs > 1 and len(jobs) > 1:
            with ProcessPoolExecutor(max_workers=args.jobs) as ex:
                futs = {ex.submit(convert_char, j): j[0] for j in jobs}
                for fut in as_completed(futs):
                    try:
                        res = fut.result()
                    except Exception as e:
                        print(f"  !! {futs[fut]}: {e!r}")
                        results.append({"folder": futs[fut], "error": repr(e)})
                        continue
                    results.append(res)
                    print(f"  {res['folder']:20} {res['totalBytes']/1e6:5.2f}MB "
                          f"atlas={res['atlasBytes']/1e6:.2f} json={res['jsonBytes']/1024:.0f}KB "
                          f"{res['encoding']} pages={res['pages']} acts={res['actions']} "
                          f"idle={res['idleFrames']} missSpr={res['missingSprites']}"
                          f"{' OVER' if res['overBudget'] else ''} ({res['seconds']}s)")
        else:
            for j in jobs:
                res = convert_char(j)
                results.append(res)
                print(f"  {res['folder']:20} {res['totalBytes']/1e6:5.2f}MB {res['encoding']}")
        # display names into roster
        for r in roster["characters"]:
            jp = os.path.join(CHARS_OUT, r["id"] + ".json")
            if os.path.exists(jp):
                m = json.load(open(jp))
                r["displayName"] = m["displayName"]
                r["name"] = m["name"]
        with open(os.path.join(OUT, "assets", "roster.json"), "w") as f:
            json.dump(roster, f, indent=1, ensure_ascii=False)
        sheet = contact_sheet(roster)
        print("contact sheet:", sheet, os.path.getsize(sheet) // 1024, "KB")
    if args.validate_only:
        sheet = contact_sheet(roster)
        print("contact sheet:", sheet, os.path.getsize(sheet) // 1024, "KB")
    problems, rows = validate(roster, budget)
    order = {r["id"]: r["index"] for r in roster["characters"]}
    if args.only or args.validate_only:  # keep rows for chars not reconverted
        prev_path = os.path.join(OUT, "conversion-report.json")
        if os.path.exists(prev_path):
            try:
                prev = {r["id"]: r for r in json.load(open(prev_path))["characters"]
                        if "id" in r}
                for r in results:
                    if "id" in r:
                        prev[r["id"]] = r
                results = list(prev.values())
            except Exception:
                pass
    if not results:  # validate-only with no prior report: rebuild from manifests
        for r in roster["characters"]:
            jp = os.path.join(CHARS_OUT, r["id"] + ".json")
            if not os.path.exists(jp):
                continue
            m = json.load(open(jp))
            total = (os.path.getsize(jp)
                     + sum(pg["bytes"] for pg in m["atlas"]["pages"])
                     + sum(v["bytes"] for v in m["portraits"].values() if v))
            results.append({
                "id": r["id"], "folder": r["folder"],
                "displayName": m["displayName"], "side": r["side"],
                "boss": r["boss"], "actions": len(m["animations"]),
                "frames": sum(len(a["frames"]) for a in m["animations"].values()),
                "idleFrames": len(m["animations"].get("0", {}).get("frames", [])),
                "uniqueSprites": m["atlas"]["uniqueSprites"],
                "spriteScale": m["atlas"]["spriteScale"],
                "missingSprites": len(m["missing"]["sprites"]),
                "missingStandardActions": m["missing"]["standardActions"],
                "pages": len(m["atlas"]["pages"]),
                "encoding": m["atlas"]["pages"][0]["encoding"],
                "atlasBytes": sum(pg["bytes"] for pg in m["atlas"]["pages"]),
                "jsonBytes": os.path.getsize(jp), "totalBytes": total,
                "overBudget": total > budget,
                "commands": len(m["commands"]), "moves": len(m["moves"])})
    results.sort(key=lambda r: order.get(r.get("id"), 99))
    report = {"budgetBytesPerChar": budget, "characters": results,
              "validation": {"problems": problems, "rows": rows},
              "totals": {"chars": len(rows),
                         "bytes": sum(r["totalBytes"] for r in rows),
                         "overBudget": [r["id"] for r in rows if r["overBudget"]],
                         "maxBytes": max((r["totalBytes"] for r in rows), default=0),
                         "avgBytes": (sum(r["totalBytes"] for r in rows) // len(rows)) if rows else 0}}
    with open(os.path.join(OUT, "conversion-report.json"), "w") as f:
        json.dump(report, f, indent=1, ensure_ascii=False)
    print(f"\nvalidation: {len(rows)}/42 manifests OK, {len(problems)} problems")
    for p in problems:
        print("  !", p)
    print(f"total {report['totals']['bytes']/1e6:.1f}MB avg "
          f"{report['totals']['avgBytes']/1e6:.2f}MB max {report['totals']['maxBytes']/1e6:.2f}MB "
          f"overBudget={report['totals']['overBudget']}")
    return 1 if problems else 0

if __name__ == "__main__":
    sys.exit(main())
