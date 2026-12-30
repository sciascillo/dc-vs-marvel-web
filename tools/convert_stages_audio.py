#!/usr/bin/env python3
"""Ultimate Fight (Pixi restart): decompile stages / screenpack / audio
from the extracted DC vs. Marvel IKENB (Ikemen GO / MUGEN) game into
web assets under ultimate-fight-pixi/assets/.

Reuses the SFF v1(PCX)+v2 parser from ultimate-fight-js/tools/convert.py
(open_sff / SFF / SFFv1 classes), adding:
  * raw (uncropped) sprite access with correct shared-palette handling
    for SFF v1 sprites whose PCX carries no palette (samepal=1) -- the
    prototype parser renders those greyscale;
  * mask=0 handling (colour 0 opaque instead of transparent).

Outputs
  assets/stages.json          [{id,name,image,layers:[{image,delta,x,y,...}],
                                bgmusic,boundleft,boundright,floory,...}]
  assets/stages/<id>.webp     composed background, 1280x720
  assets/stages/<id>/layers/*.webp   individual BG layers at native size
  assets/screenpack.json      system.def/fight.def summary + UI manifest
  assets/ui/*.png             lifebars, cursors, frames, title, marquees...
  assets/ui/{title,select,versus}-bg.webp   composed screen backgrounds
  assets/audio.json           music + sfx manifest (semantic aliases)
  assets/audio/*.ogg          title/select/versus/victory music (96 kbps)
  assets/audio/sfx/*.ogg      common/fight/system SND samples + char voices
  assets/logo.png             copy of assets/ultimate-fight-logo.png
  ../CREDITS.txt              original credits + fan-work disclaimer

Coordinate system for stages (Pixi-ready):
  MUGEN localcoord 320x240 scaled x3 -> 720 px tall. The composed image
  and every layer x/y live in a 1280x720 space whose centre x=640 is the
  MUGEN stage centre (camera x=0); layer x = 640 + 3*(startx-axisx),
  layer y = 3*(starty-axisy). floory = 3*zoffset. Layer images are kept
  at native resolution; multiply by layer.scale (=[3*sx,3*sy]) with
  nearest-neighbour filtering. Parallax: screen offset for a camera at
  camX (px) is x - camX*delta[0] (same for y/delta[1]).
  Anim BG elements are exported as their first frame (actionno and
  frameCount recorded); BGCtrl motion (sin/velset/...) is not baked.
  layerno=1 (foreground) layers are exported but excluded from the
  composed background so Pixi can draw them in front of the fighters.

Run:  python3 tools/convert_stages_audio.py [--skip-audio]
Requires: Pillow, numpy, ffmpeg (audio only).
"""
import io, json, os, re, shutil, struct, subprocess, sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]          # dc-vs-marvel-web/
PIXI = Path(__file__).resolve().parents[1]          # ultimate-fight-pixi/
GAME = ROOT / "work/extracted/DC vs. Marvel  IKENB"
OUT = PIXI / "assets"
SCALE = 3.0
W, H = 1280, 720

# --- reuse prototype SFF parser -------------------------------------------
import importlib.util
_spec = importlib.util.spec_from_file_location(
    "uf_convert", ROOT / "ultimate-fight-js/tools/convert.py")
conv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(conv)
open_sff = conv.open_sff

WARNINGS = []
def warn(msg):
    WARNINGS.append(msg)
    print("  !", msg, file=sys.stderr)

def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

def decode_pcx(data):
    """Tolerant 8-bit PCX decoder fallback (PIL raises 'buffer overrun'
    on several stage sprites whose RLE stream is short/padded).
    -> (P-mode Image, palette list or None)"""
    if len(data) < 128 or data[0] != 10:
        raise ValueError("not PCX")
    xmin, ymin, xmax, ymax = struct.unpack_from("<HHHH", data, 4)
    w, h = xmax - xmin + 1, ymax - ymin + 1
    planes = data[65]
    bpl = struct.unpack_from("<H", data, 66)[0]
    need = bpl * planes * h
    out = bytearray()
    i = 128
    while len(out) < need and i < len(data):
        b = data[i]; i += 1
        if b >= 0xC0:
            cnt = b & 0x3F
            if i >= len(data):
                break
            out.extend([data[i]] * cnt); i += 1
        else:
            out.append(b)
    out.extend(b"\x00" * (need - len(out)))
    rows = [bytes(out[r * bpl * planes:r * bpl * planes + w]) for r in range(h)]
    img = Image.frombytes("P", (w, h), b"".join(rows))
    pal = None
    if len(data) >= 769 and data[-769] == 0x0C:
        pal = list(data[-768:])
    return img, pal

# --- raw sprite access (uncropped, shared palette, mask) -------------------
class RawSFF:
    """Wraps conv SFF/SFFv1; sprite(grp,num,mask) -> (RGBA img, ax, ay)."""
    def __init__(self, path):
        self.path = Path(path)
        self.sff = open_sff(str(path))
        self.is_v1 = isinstance(self.sff, conv.SFFv1)
        self._cache = {}
        self._palettes = {}   # v1: header index -> palette list or None
        if self.is_v1:
            prev = None
            for i, hd in enumerate(self.sff.headers):
                pal = None
                if hd["size"] > 0:
                    raw = self.sff.data[hd["ofs"]:hd["ofs"] + hd["size"]]
                    try:
                        im = Image.open(io.BytesIO(raw))
                        im.load()
                        pal = im.getpalette()
                    except Exception:
                        try:
                            _im, pal = decode_pcx(raw)
                        except Exception:
                            pal = None
                if pal:
                    prev = pal
                self._palettes[i] = pal if pal else prev

    def sprite(self, grp, num, mask=1):
        key = (grp, num, mask)
        if key in self._cache:
            return self._cache[key]
        res = self._sprite_v1(grp, num, mask) if self.is_v1 \
            else self._sprite_v2(grp, num, mask)
        self._cache[key] = res
        return res

    def _resolve(self, grp, num):
        idx = self.sff.by_key.get((grp, num))
        if idx is None:
            return None, None
        hd = self.sff.headers[idx]
        seen = set()
        while hd["size"] == 0 and hd.get("link", 0) < len(self.sff.headers) \
                and hd["link"] not in seen:
            seen.add(hd["link"])
            idx = hd["link"]
            hd = self.sff.headers[idx]
        return idx, hd

    def _sprite_v1(self, grp, num, mask):
        idx, hd = self._resolve(grp, num)
        if hd is None or hd["size"] == 0:
            return None
        raw = self.sff.data[hd["ofs"]:hd["ofs"] + hd["size"]]
        try:
            im = Image.open(io.BytesIO(raw))
            im.load()
        except Exception:
            try:
                im, pal = decode_pcx(raw)
                if pal:
                    im.putpalette(pal)
            except Exception as e:
                warn(f"{self.path.name} sprite {grp},{num}: {e}")
                return None
        if im.mode in ("P", "L"):
            pal = im.getpalette() or self._palettes.get(idx)
            idx_img = im if im.mode == "P" else im.convert("P")
            if pal:
                idx_img.putpalette(pal)
            rgba = idx_img.convert("RGBA")
            if mask:
                px = idx_img.tobytes()
                alpha = bytes(0 if b == 0 else 255 for b in px)
                rgba.putalpha(Image.frombytes("L", im.size, alpha))
        else:
            rgba = im.convert("RGBA")
            if not mask:
                rgba.putalpha(255)
        return rgba, hd["ax"], hd["ay"]

    def _sprite_v2(self, grp, num, mask):
        idx, hd = self._resolve(grp, num)
        if hd is not None and hd["size"] > 0 and hd["fmt"] in (10, 11, 12):
            # Indexed PNG: embedded palette is a dummy; the real palette
            # is in the SFF palette section (prototype renders these black).
            raw = self.sff.data[hd["ofs"]:hd["ofs"] + hd["size"]]
            try:
                body = raw[raw.index(b"\x89PNG"):]
                im = Image.open(io.BytesIO(body)); im.load()
            except Exception as e:
                warn(f"{self.path.name} sprite {grp},{num}: {e}")
                return None
            if im.mode == "P":
                pal = self.sff.palettes[hd["pal"]][3] \
                    if hd["pal"] < len(self.sff.palettes) else [(0,0,0,0)]*256
                rgba = Image.new("RGBA", im.size)
                rgba.putdata([pal[b] if b < len(pal) else (0,0,0,0)
                              for b in im.tobytes()])
                if not mask:
                    rgba.putalpha(255)
                return rgba, hd["ax"], hd["ay"]
            rgba = im.convert("RGBA")
            if not mask:
                rgba.putalpha(255)
            return rgba, hd["ax"], hd["ay"]
        # prototype parser crops to bbox and adjusts axis accordingly
        spr = self.sff.sprite(grp, num)
        if spr is None:
            return None
        img, ax, ay = spr
        img = img.copy()
        if not mask:
            img.putalpha(255)
        return img, ax, ay

# --- MUGEN .def parsing (duplicate sections preserved) ---------------------
def parse_def(path):
    """-> list of (section_name, {key: value_str}, [raw action lines])"""
    sections = []
    cur = None
    for raw in Path(path).read_text(errors="ignore").splitlines():
        line = raw.split(";")[0].strip()
        if not line:
            continue
        m = re.match(r"\[(.+)\]\s*$", line)
        if m:
            cur = (m.group(1).strip(), {}, [])
            sections.append(cur)
            continue
        if cur is None:
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            cur[1][k.strip().lower()] = v.strip()
        else:
            cur[2].append(line)
    return sections

def section(sections, name):
    name = name.lower()
    for n, kv, lines in sections:
        if n.lower() == name:
            return kv
    return {}

def num(v, default=0.0):
    try:
        return float(str(v).strip().strip('"'))
    except (ValueError, AttributeError):
        return default

def pair(v, default=(0.0, 0.0)):
    try:
        p = [float(x) for x in str(v).split(",")[:2]]
        return (p[0], p[1]) if len(p) == 2 else default
    except ValueError:
        return default

def parse_actions(sections):
    """[Begin Action N] -> [(grp,num,ox,oy,ticks), ...]"""
    actions = {}
    for name, kv, lines in sections:
        m = re.match(r"begin action (\d+)", name, re.I)
        if not m:
            continue
        frames = []
        for line in lines:
            p = [x.strip() for x in line.split(",")]
            if len(p) >= 5:
                try:
                    fr = tuple(int(float(p[i])) for i in range(5))
                except ValueError:
                    continue
                trans = p[6].upper() if len(p) > 6 else ""
                frames.append(fr + (trans,))
        if frames:
            actions[int(m.group(1))] = frames
    return actions

# --- compositing ------------------------------------------------------------
def blend(canvas, img, x, y, trans="none", alpha=None, window=None):
    """Blend RGBA img onto float canvas (H,W,3) at integer x,y."""
    h, w = img.height, img.width
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(canvas.shape[1], x + w), min(canvas.shape[0], y + h)
    if window:
        x0, y0 = max(x0, window[0]), max(y0, window[1])
        x1, y1 = min(x1, window[2]), min(y1, window[3])
    if x1 <= x0 or y1 <= y0:
        return
    src = np.asarray(img, dtype=np.float32)[y0 - y:y1 - y, x0 - x:x1 - x]
    a = src[:, :, 3:4] / 255.0
    rgb = src[:, :, :3]
    dst = canvas[y0:y1, x0:x1]
    t = (trans or "none").lower()
    if t in ("add", "add1"):
        k = 0.5 if t == "add1" else 1.0
        canvas[y0:y1, x0:x1] = np.minimum(255, dst + rgb * a * k)
    elif t == "addalpha" and alpha:
        sa, da = alpha[0] / 256.0, alpha[1] / 256.0
        canvas[y0:y1, x0:x1] = np.minimum(255, rgb * a * sa + dst * (1 - a + a * da))
    elif t == "sub":
        canvas[y0:y1, x0:x1] = np.maximum(0, dst - rgb * a)
    else:  # none / normal
        canvas[y0:y1, x0:x1] = rgb * a + dst * (1 - a)

def bg_layers(sections, prefix="bg"):
    """Yield BG element dicts from sections named '<prefix> ...'."""
    for name, kv, _ in sections:
        low = name.lower()
        if low == prefix + "def" or not low.startswith(prefix + " "):
            continue
        typ = kv.get("type", "normal").lower()
        if typ not in ("normal", "anim", "parallax"):
            continue
        yield name[len(prefix):].strip(), kv

def layer_geometry(kv, actions):
    """-> (grp,num,extra_ox,extra_oy,frame_count) or None"""
    typ = kv.get("type", "normal").lower()
    if typ == "anim":
        act = actions.get(int(num(kv.get("actionno", -1), -1)))
        if not act:
            return None
        g, n, ox, oy, _t, ftrans = act[0]
        return g, n, ox, oy, len(act), ftrans
    if "spriteno" not in kv:
        return None
    g, n = pair(kv["spriteno"], (None, None))
    if g is None:
        return None
    return int(g), int(n), 0, 0, 1, ""

def frame_trans(kv, ftrans):
    """Effective (trans, alpha): BG kv wins, else anim frame code
    A=add, A1=add1, S=sub, ASxDy=addalpha alpha x,y."""
    if kv.get("trans"):
        return kv["trans"].lower(), (pair(kv["alpha"]) if "alpha" in kv else None)
    m = re.match(r"AS(\d+)D(\d+)", ftrans or "")
    if m:
        return "addalpha", (float(m.group(1)), float(m.group(2)))
    return {"A": "add", "A1": "add1", "S": "sub"}.get(ftrans or "", "none"), None


def bgctrl_initially_disabled(sections):
    """BG element ids disabled at time 0 by a BGCtrlDef Enable/Visible
    controller (timed sequences such as Genosha PHASE II-IV screens).
    -> set of ctrlIDs"""
    disabled, ctrl_ids = set(), []
    for name, kv, _lines in sections:
        low = name.lower()
        if low.startswith("bgctrldef"):
            ctrl_ids = [int(float(x)) for x in kv.get("ctrlid", "").split(",")
                        if x.strip().lstrip("-").replace(".", "").isdigit()]
        elif low.startswith("bgctrl"):
            if kv.get("type", "").lower() in ("enable", "visible") \
                    and num(kv.get("time", -1), -1) == 0 \
                    and num(kv.get("value", 1), 1) == 0:
                disabled.update(ctrl_ids)
    return disabled

def compose(sections, sff, actions, width, height, centre_x, prefix="bg",
            clear=(0, 0, 0)):
    canvas = np.zeros((height, width, 3), dtype=np.float32)
    canvas[:] = clear
    disabled = bgctrl_initially_disabled(sections)
    for _name, kv in bg_layers(sections, prefix):
        if "id" in kv and int(num(kv["id"], -999)) in disabled:
            continue  # timed element, off at t=0
        if int(num(kv.get("layerno", 0))) > 0:
            continue
        geo = layer_geometry(kv, actions)
        if not geo:
            continue
        g, n, ox, oy, _fc, ftrans = geo
        if g < 0 or n < 0:
            continue
        spr = sff.sprite(g, n, mask=int(num(kv.get("mask", 1))))
        if not spr:
            continue
        img, ax, ay = spr
        sx, sy = pair(kv.get("scalestart", "1,1"), (1, 1))
        startx, starty = pair(kv.get("start", "0,0"))
        nw = max(1, round(img.width * SCALE * sx))
        nh = max(1, round(img.height * SCALE * sy))
        if nw > 6000 or nh > 4000:
            continue
        simg = img.resize((nw, nh), Image.NEAREST)
        x = round(centre_x + SCALE * (startx + ox - ax * sx))
        y = round(SCALE * (starty + oy - ay * sy))
        tile = pair(kv.get("tile", "0,0"))
        tsp = pair(kv.get("tilespacing", "0,0"))
        stepx = nw + round(tsp[0] * SCALE)
        stepy = nh + round(tsp[1] * SCALE)
        xs = [x]
        if tile[0] and stepx > 0:
            xx = x
            while xx - stepx > -nw:
                xx -= stepx; xs.append(xx)
            xx = x
            while xx + stepx < width:
                xx += stepx; xs.append(xx)
        ys = [y]
        if tile[1] and stepy > 0:
            yy = y
            while yy - stepy > -nh:
                yy -= stepy; ys.append(yy)
            yy = y
            while yy + stepy < height:
                yy += stepy; ys.append(yy)
        trans, alpha = frame_trans(kv, ftrans)
        if alpha and trans == "addalpha" and alpha[0] <= 2:
            continue  # near-invisible duplicate pass
        window = None
        if "window" in kv:
            try:
                wv = [float(v) for v in kv["window"].split(",")[:4]]
                window = (round(centre_x + (wv[0] - 160) * SCALE),
                          round(wv[1] * SCALE),
                          round(centre_x + (wv[2] - 160) * SCALE),
                          round(wv[3] * SCALE))
            except ValueError:
                pass
        for yy in ys:
            for xx in xs:
                blend(canvas, simg, xx, yy, trans, alpha, window)
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), "RGB")

# --- stages -----------------------------------------------------------------
NICE_NAMES = {
    "metropolisroof": "Metropolis Rooftop",
    "oanmoon": "Oa Moon",
    "thehandfortress": "The Hand Fortress",
    "yda-operation-genosha": "Genosha",
    "asgard-bifrost": "Asgard Bifrost",
    "daysfuturepast": "Days of Future Past",
    "exports": "Private Exports",
    "barwithnoname": "Bar With No Name",
    "gotham-city": "Gotham City",
    "hippolyta-s-palace": "Hippolyta's Palace",
    "lobo": "Czarnian Bar",
    "stronghold": "Space Stronghold",
    "newyorka-d": "New York A.D.",
    "shield-helicarrier": "S.H.I.E.L.D. Helicarrier",
    "yancyst": "Yancy Street",
    "roxxonrooftop": "Roxxon Rooftop",
    "latveria": "Castle Von Doom (Latveria)",
    "ultimate-bayou-hideout": "Ultimate Bayou Hideout",
    "balanceofthemultiverse": "Balance of the Multiverse",
}

def stage_id(def_path):
    base = def_path.stem
    for _ in range(3):
        base = re.sub(r"(_1\.1NoZoom|-1\.0-480|\(NoGuest\)| \(Widow & Fury\))$", "", base)
    return slug(base)

def convert_stages():
    select = parse_def(GAME / "data/select.def")
    extra = []
    in_extra = False
    for raw in (GAME / "data/select.def").read_text(errors="ignore").splitlines():
        line = raw.split(";")[0].strip()
        if line.lower() == "[extrastages]":
            in_extra = True
            continue
        if line.startswith("["):
            in_extra = False
        if in_extra and line:
            extra.append(line.replace("\\", "/"))
    stages, skipped = [], []
    for rel in extra:
        def_path = GAME / rel
        if not def_path.exists():
            skipped.append(rel)
            warn(f"ExtraStage missing, skipped: {rel}")
            continue
        sections = parse_def(def_path)
        info = section(sections, "Info")
        camera = section(sections, "Camera")
        stageinfo = section(sections, "StageInfo")
        music = section(sections, "Music")
        bgdef = section(sections, "BGdef")
        sid = stage_id(def_path)
        name = NICE_NAMES.get(sid) or info.get("name", sid).strip(' "')
        spr_rel = bgdef.get("spr", "").replace("\\", "/").strip()
        sff_path = None
        for cand in (GAME / spr_rel, def_path.parent / Path(spr_rel).name,
                     def_path.with_suffix(".sff")):
            if cand.exists():
                sff_path = cand
                break
        if sff_path is None:
            skipped.append(rel)
            warn(f"stage SFF not found ({spr_rel}), skipped: {rel}")
            continue
        sff = RawSFF(sff_path)
        actions = parse_actions(sections)
        out_dir = OUT / "stages" / sid / "layers"
        out_dir.mkdir(parents=True, exist_ok=True)
        layers, exported = [], {}
        disabled = bgctrl_initially_disabled(sections)
        for lname, kv in bg_layers(sections):
            geo = layer_geometry(kv, actions)
            if not geo:
                continue
            g, n, ox, oy, frame_count, ftrans = geo
            mask = int(num(kv.get("mask", 1)))
            if g < 0 or n < 0:
                continue  # disabled placeholder in the .def
            spr = sff.sprite(g, n, mask=mask)
            if not spr:
                warn(f"{sid}: layer '{lname}' sprite {g},{n} missing")
                continue
            img, ax, ay = spr
            if img.width < 2 or img.height < 2:
                continue
            sx, sy = pair(kv.get("scalestart", "1,1"), (1, 1))
            startx, starty = pair(kv.get("start", "0,0"))
            x = round(W / 2 + SCALE * (startx + ox - ax * sx))
            y = round(SCALE * (starty + oy - ay * sy))
            tile = [int(pair(kv.get("tile", "0,0"))[0]),
                    int(pair(kv.get("tile", "0,0"))[1])]
            # drop layers that can never enter view (camera +-~700px)
            if not tile[0] and (x + img.width * SCALE * sx < -900 or x > W + 900):
                continue
            if not tile[1] and (y + img.height * SCALE * sy < -500 or y > H + 500):
                continue
            trans, alpha = frame_trans(kv, ftrans)
            if alpha and trans == "addalpha" and alpha[0] <= 2:
                continue
            key = (g, n, mask)
            if key not in exported:
                fname = f"{g}_{n}" + ("" if mask else "_opaque") + ".webp"
                img.save(out_dir / fname, quality=88, method=4)
                exported[key] = f"assets/stages/{sid}/layers/{fname}"
            delta = pair(kv.get("delta", "1,1"), (1, 1))
            layer = {
                "image": exported[key],
                "delta": [delta[0], delta[1]],
                "x": x, "y": y,
                "name": lname,
                "sprite": [g, n],
                "scale": [round(SCALE * sx, 4), round(SCALE * sy, 4)],
                "layerno": int(num(kv.get("layerno", 0))),
                "tile": tile,
                "tilespacing": [round(pair(kv.get("tilespacing", "0,0"))[0] * SCALE),
                                round(pair(kv.get("tilespacing", "0,0"))[1] * SCALE)],
                "trans": trans,
            }
            if alpha:
                layer["alpha"] = [alpha[0], alpha[1]]
            if "id" in kv and int(num(kv["id"], -999)) in disabled:
                layer["initiallyVisible"] = False
            if kv.get("type", "").lower() == "anim":
                layer["actionno"] = int(num(kv.get("actionno", -1), -1))
                layer["frameCount"] = frame_count
            vel = pair(kv.get("velocity", "0,0"))
            if vel != (0.0, 0.0):
                layer["velocity"] = [vel[0], vel[1]]
            layers.append(layer)
        # composed background
        clear = (0, 0, 0)
        if "bgclearcolor" in bgdef:
            try:
                clear = tuple(int(float(v)) for v in
                              bgdef["bgclearcolor"].split(",")[:3])
            except ValueError:
                pass
        bg = compose(sections, sff, actions, W, H, W / 2, clear=clear)
        bg_path = OUT / "stages" / f"{sid}.webp"
        bg_path.parent.mkdir(parents=True, exist_ok=True)
        bg.save(bg_path, quality=84, method=4)
        # bgmusic: referenced file usually absent from the archive
        bgmusic, bgmusic_orig = None, music.get("bgmusic", "").strip() or None
        if bgmusic_orig:
            cand = GAME / bgmusic_orig.replace("\\", "/")
            if cand.exists() and cand.is_file() and cand.suffix.lower() in (
                    ".mp3", ".ogg", ".wav"):
                dst = OUT / "audio/stages" / f"{sid}.ogg"
                if ffmpeg_ogg(cand, dst, "96k"):
                    bgmusic = f"assets/audio/stages/{sid}.ogg"
        zoffset = num(stageinfo.get("zoffset", 210), 210)
        entry = {
            "id": sid,
            "name": name,
            "image": f"assets/stages/{sid}.webp",
            "layers": layers,
            "bgmusic": bgmusic,
            "bgmusicOriginal": bgmusic_orig,
            "boundleft": int(num(camera.get("boundleft", -160))),
            "boundright": int(num(camera.get("boundright", 160))),
            "floory": round(zoffset * SCALE),
            "author": info.get("author", info.get("authort", "")).strip(' "') or None,
            "sourceDef": rel,
        }
        stages.append(entry)
        print(f"stage {sid}: {len(layers)} layers "
              f"({len(exported)} sprites), bg {bg_path.stat().st_size//1024}KB, "
              f"floorY={entry['floory']} bounds={entry['boundleft']}..{entry['boundright']}")
    (OUT / "stages.json").write_text(json.dumps(
        {"coordinateSystem": "1280x720, MUGEN 320x240 x3, centre x=640 = stage centre; "
                             "layer x/y = top-left at camera 0; parallax offset = -cam*delta; "
                             "layer images native size, draw at layer.scale (nearest)",
         "stages": stages, "skippedMissing": skipped}, indent=1))
    return stages, skipped

# --- screenpack -------------------------------------------------------------
UI_SPRITES = [
    # (file, source sff, grp, num, description)
    ("title-logo.png", "system", 0, 0, "title screen logo art"),
    ("select-bg-space.png", "system", 0, 1, "select/victory space background"),
    ("options-bg.png", "system", 0, 2, "options background"),
    ("title-bg.png", "system", 100, 0, "title/versus space background"),
    ("select-marquee.png", "system", 100, 1, "'player select' marquee"),
    ("versus-marquee.png", "system", 100, 2, "'prepare to fight' marquee"),
    ("cell-frame.png", "system", 150, 0, "select cell frame (portrait frame)"),
    ("cursor-p1-wide.png", "system", 160, 0, "P1 select cursor (wide)"),
    ("cursor-p2-wide.png", "system", 160, 1, "P2 select cursor (wide)"),
    ("cursor-p1.png", "system", 161, 0, "P1 select cursor"),
    ("cursor-p2.png", "system", 161, 1, "P2 select cursor"),
    ("floor-oval.png", "system", 170, 0, "select floor oval"),
    ("floor-oval-wide.png", "system", 170, 1, "select/vs floor oval (wide)"),
    ("teammenu-cursor-p1.png", "system", 180, 0, "team menu cursor P1"),
    ("teammenu-icon-p1.png", "system", 181, 0, "team menu value icon P1"),
    ("teammenu-empty-p1.png", "system", 182, 0, "team menu empty icon P1"),
    ("teammenu-cursor-p2.png", "system", 190, 0, "team menu cursor P2"),
    ("teammenu-icon-p2.png", "system", 191, 0, "team menu value icon P2"),
    ("teammenu-empty-p2.png", "system", 192, 0, "team menu empty icon P2"),
    ("vs-logo.png", "system", 210, 1, "chrome VS logo"),
    ("band.png", "system", 220, 2, "versus black band tile"),
    ("lifebar-bg.png", "fight", 0, 0, "lifebar background/frame"),
    ("lifebar-bg-simul.png", "fight", 0, 1, "simul lifebar background"),
    ("lifebar-frame-simul.png", "fight", 1, 1, "simul lifebar front frame"),
    ("lifebar-mid.png", "fight", 2, 0, "lifebar damage (mid) fill"),
    ("lifebar-front.png", "fight", 3, 0, "lifebar front fill"),
    ("lifebar-front-simul.png", "fight", 3, 1, "simul lifebar front fill"),
    ("lifebar-front-p34.png", "fight", 3, 2, "P3/P4 lifebar front fill"),
    ("powerbar-front.png", "fight", 4, 0, "powerbar front fill"),
    ("timer-bg.png", "fight", 5, 0, "timer background"),
    ("teammate-bg.png", "fight", 70, 0, "turns teammate portrait bg"),
    ("win-icon-normal.png", "fight", 100, 0, "win icon: normal"),
    ("win-icon-special.png", "fight", 101, 0, "win icon: special"),
    ("win-icon-hyper.png", "fight", 102, 0, "win icon: hyper"),
    ("win-icon-throw.png", "fight", 103, 0, "win icon: throw"),
    ("win-icon-cheese.png", "fight", 104, 0, "win icon: cheese"),
    ("win-icon-timeover.png", "fight", 105, 0, "win icon: time over"),
    ("win-icon-suicide.png", "fight", 106, 0, "win icon: suicide"),
    ("win-icon-teammate.png", "fight", 107, 0, "win icon: teammate"),
    ("win-icon-perfect.png", "fight", 110, 0, "win icon: perfect overlay"),
    ("timeout.png", "fight", 220, 0, "time over art"),
]
# animated UI art exported frame by frame
UI_ANIMS = [("fight", 80, 10, "FIGHT! animation frames"),
            ("ko", 200, 5, "K.O. animation frames")]

def convert_screenpack():
    system = parse_def(GAME / "data/system.def")
    fight = parse_def(GAME / "data/fight.def")
    sffs = {"system": RawSFF(GAME / "data/system.sff"),
            "fight": RawSFF(GAME / "data/fight.sff")}
    ui_dir = OUT / "ui"
    ui_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for fname, src, g, n, desc in UI_SPRITES:
        spr = sffs[src].sprite(g, n, mask=1)
        if not spr:
            warn(f"ui sprite missing {src} {g},{n} ({fname})")
            continue
        img, ax, ay = spr
        img.save(ui_dir / fname)
        manifest.append({"file": f"assets/ui/{fname}", "source": f"{src}.sff",
                         "sprite": [g, n], "size": [img.width, img.height],
                         "axis": [ax, ay], "description": desc})
    for prefix, grp, count, desc in UI_ANIMS:
        frames = []
        for n in range(count):
            spr = sffs["fight"].sprite(grp, n, mask=1)
            if not spr:
                continue
            img, ax, ay = spr
            fname = f"{prefix}-{n}.png"
            img.save(ui_dir / fname)
            frames.append({"file": f"assets/ui/{fname}", "sprite": [grp, n],
                           "size": [img.width, img.height], "axis": [ax, ay]})
        manifest.append({"animation": prefix, "source": "fight.sff",
                         "description": desc, "frames": frames})
    # composed screen backgrounds at 960x720 (320x240 x3, centre x=480)
    actions = parse_actions(system)
    for label, prefix in (("title", "titlebg"), ("select", "selectbg"),
                          ("versus", "versusbg")):
        img = compose(system, sffs["system"], actions, 960, 720, 480,
                      prefix=prefix)
        img.save(ui_dir / f"{label}-bg.webp", quality=84, method=4)
        manifest.append({"file": f"assets/ui/{label}-bg.webp",
                         "description": f"composed {label} background 960x720 "
                                        "(layerno=1 marquees excluded)",
                         "size": [960, 720]})
    def summary(sections, names):
        out = {}
        for nm in names:
            kv = section(sections, nm)
            if kv:
                out[nm] = {k: v for k, v in kv.items()}
        return out
    doc = {
        "coordinateSystem": "MUGEN 320x240; multiply positions by 3 for 720p. "
                            "UI sprites exported at native size with axis.",
        "system": summary(system, ["Info", "Files", "Music", "Title Info",
                                   "Select Info", "VS Screen", "Victory Screen",
                                   "Win Screen", "Option Info"]),
        "fight": summary(fight, ["Files", "Lifebar", "Simul Lifebar", "Powerbar",
                                 "Face", "Name", "Time", "Combo", "Round",
                                 "WinIcon"]),
        "uiSprites": manifest,
        "notes": [
            "Select grid 3x14 (DC left, Marvel right), cell 21x21 at pos 6,172, "
            "cell frame sprite 150,0 scaled 0.68, cursors 161,0/161,1.",
            "Lifebar P1 range x 33..140, P2 mirrored at x=320; front fill 3,0, "
            "mid/damage fill 2,0, frame 0,0. Powerbar fill 4,0 range 32..138.",
            "cell.random.spr 151,0 is referenced in system.def but absent from system.sff.",
            "Fonts referenced (font/dcvm_small.fnt, kof99-remix.fnt, jg.fnt, "
            "kof99name.fnt, dcvm_large.fnt) are MUGEN bitmap fonts, not exported.",
        ],
    }
    (OUT / "screenpack.json").write_text(json.dumps(doc, indent=1))
    print(f"screenpack: {len(manifest)} ui entries")
    return doc

# --- audio ------------------------------------------------------------------
def ffmpeg_ogg(src, dst, bitrate="96k", mono=False, rate=None):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not shutil.which("ffmpeg"):
        warn("ffmpeg not available, audio skipped")
        return False
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src),
           "-vn", "-c:a", "libvorbis", "-b:a", bitrate]
    if mono:
        cmd += ["-ac", "1"]
    if rate:
        cmd += ["-ar", str(rate)]
    cmd += [str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not dst.exists():
        warn(f"ffmpeg failed {src} -> {dst}: {r.stderr.strip()[:200]}")
        return False
    return True

def parse_snd(path):
    """MUGEN .snd: 512B header, then linked subheaders + embedded WAVs.
    -> [(group, sample, wav_bytes)]"""
    d = Path(path).read_bytes()
    if d[:12] != b"ElecbyteSnd\x00":
        warn(f"not a SND file: {path}")
        return []
    n, first = struct.unpack_from("<II", d, 16)
    out, o = [], first
    for _ in range(n):
        if o + 16 > len(d):
            break
        nxt, length, grp, samp = struct.unpack_from("<IIII", d, o)
        wav = d[o + 16:o + 16 + length]
        if wav[:4] == b"RIFF":
            out.append((grp, samp, wav))
        if not nxt:
            break
        o = nxt
    return out

def wav_duration(wav):
    try:
        rate = struct.unpack_from("<I", wav, 24)[0]
        byte_rate = struct.unpack_from("<I", wav, 28)[0]
        return round((len(wav) - 44) / byte_rate, 3) if byte_rate else None
    except struct.error:
        return None

# semantic aliases for the well-known MUGEN sound slots
SFX_ALIASES = {
    "fight": {(0, 1): "announcer-round1", (0, 2): "announcer-round2",
              (0, 3): "announcer-round3", (1, 0): "announcer-fight",
              (2, 0): "announcer-ko", (2, 1): "announcer-double-ko",
              (2, 2): "announcer-time-over", (21, 0): "power-level-up"},
    "system": {(100, 0): "cursor-move", (100, 1): "cursor-alt",
               (100, 2): "cursor-done-cancel", (100, 3): "system-100-3",
               (100, 5): "system-100-5"},
    "common": {(5, 0): "hit-light-1", (5, 1): "hit-light-2",
               (5, 2): "hit-medium-1", (5, 3): "hit-medium-2",
               (5, 4): "hit-heavy", (6, 0): "guard-block",
               (7, 0): "fall-land-1", (7, 1): "fall-land-2"},
}
VOICE_GROUPS = {170: "win", 180: "intro", 181: "intro2", 182: "intro3",
                190: "winpose", 191: "winpose2", 192: "winpose3",
                195: "taunt"}

def convert_audio():
    system = parse_def(GAME / "data/system.def")
    music_kv = section(system, "Music")
    wanted = {"title": music_kv.get("title.bgm", "sound/title.ogg"),
              "select": music_kv.get("select.bgm", "sound/Kaffein.mp3"),
              "versus": music_kv.get("vs.bgm", "sound/versus.ogg"),
              "victory": music_kv.get("victory.bgm", "sound/02-Select.mp3")}
    music = {}
    for label, rel in wanted.items():
        src = GAME / rel.replace("\\", "/").strip()
        dst = OUT / "audio" / f"{label}.ogg"
        if src.exists() and ffmpeg_ogg(src, dst, "96k"):
            music[label] = {"file": f"assets/audio/{label}.ogg",
                            "source": rel.strip(),
                            "loop": music_kv.get(
                                {"title": "title.bgm.loop", "select": "select.bgm.loop",
                                 "versus": "vs.bgm.loop",
                                 "victory": "victory.bgm.loop"}[label], "1") == "1",
                            "bytes": dst.stat().st_size}
            print(f"music {label}: {src.name} -> {dst.stat().st_size//1024}KB")
        else:
            warn(f"music {label} source missing: {rel}")
    sfx = {"common": [], "fight": [], "system": [], "voices": {}}
    tmp = OUT / "audio/sfx/.tmp.wav"
    for bank in ("common", "fight", "system"):
        for grp, samp, wav in parse_snd(GAME / f"data/{bank}.snd"):
            alias = SFX_ALIASES.get(bank, {}).get((grp, samp))
            name = alias or f"{bank}-{grp}-{samp}"
            dst = OUT / f"audio/sfx/{name}.ogg"
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(wav)
            if ffmpeg_ogg(tmp, dst, "48k", mono=True, rate=22050):
                sfx[bank].append({"file": f"assets/audio/sfx/{name}.ogg",
                                  "group": grp, "sample": samp,
                                  "alias": alias,
                                  "duration": wav_duration(wav),
                                  "bytes": dst.stat().st_size})
        print(f"sfx {bank}: {len(sfx[bank])} samples")
    # Per-character voice lines: PlaySnd slots referenced from intro /
    # win / taunt states (170-199) in the character .cns, plus the
    # standard voice groups. (Full char SND banks total ~440MB /
    # 3462 samples; this exports the voice subset, max 8 per char.)
    chars_dir = GAME / "chars"
    for char_dir in sorted(p for p in chars_dir.iterdir() if p.is_dir()):
        snds = sorted(char_dir.glob("*.snd"))
        if not snds:
            continue
        cid = slug(char_dir.name)
        wanted = {}   # (grp,samp) -> kind
        for cns in sorted(char_dir.glob("*.cns")):
            state = None
            for raw in cns.read_text(errors="ignore").splitlines():
                line = raw.split(";")[0].strip()
                m = re.match(r"\[(?:statedef|state)\s+(\d+)", line, re.I)
                if m:
                    state = int(m.group(1)); continue
                if state is not None and 170 <= state <= 199:
                    m = re.match(r"value\s*=\s*S?(\d+)\s*,\s*(\d+)", line, re.I)
                    if m:
                        wanted.setdefault((int(m.group(1)), int(m.group(2))),
                                          VOICE_GROUPS.get(state, f"state{state}"))
        samples = {(g, s): wav for g, s, wav in parse_snd(snds[0])}
        for grp, kind in VOICE_GROUPS.items():
            for (g, s) in samples:
                if g == grp:
                    wanted.setdefault((g, s), kind)
                    break
        entries = []
        for (grp, samp), kind in sorted(wanted.items()):
            if len(entries) >= 8 or (grp, samp) not in samples:
                continue
            wav = samples[(grp, samp)]
            dur = wav_duration(wav)
            if dur and dur > 8:
                continue
            name = f"{cid}-{kind}-{grp}-{samp}"
            dst = OUT / f"audio/sfx/voices/{name}.ogg"
            tmp.write_bytes(wav)
            if ffmpeg_ogg(tmp, dst, "48k", mono=True, rate=22050):
                entries.append({"file": f"assets/audio/sfx/voices/{name}.ogg",
                                "group": grp, "sample": samp,
                                "kind": kind, "duration": dur,
                                "bytes": dst.stat().st_size})
        if entries:
            sfx["voices"][cid] = entries
    if tmp.exists():
        tmp.unlink()
    print(f"voices: {sum(len(v) for v in sfx['voices'].values())} samples "
          f"for {len(sfx['voices'])} characters")
    doc = {"music": music, "sfx": sfx,
           "notes": ["Music re-encoded Ogg Vorbis 96 kbps stereo; SFX/voices "
                     "48 kbps mono 22050 Hz (some source WAVs are 11025 Hz, which libvorbis rejects at higher bitrates). Stage bgmusic files are referenced in the "
                     "stage .def files but absent from the archive (see "
                     "stages.json bgmusicOriginal), so stages are silent "
                     "unless a fallback track is chosen in the engine.",
                     "Common-bank aliases follow standard MUGEN slots "
                     "(5,x hits, 6,0 guard, 7,x landing); remaining samples "
                     "keep bank-group-sample names."]}
    (OUT / "audio.json").write_text(json.dumps(doc, indent=1))
    return doc

# --- credits + logo ---------------------------------------------------------
def convert_credits_logo():
    logo_src = ROOT / "assets/ultimate-fight-logo.png"
    if logo_src.exists():
        shutil.copyfile(logo_src, OUT / "logo.png")
        print(f"logo: {OUT/'logo.png'} ({logo_src.stat().st_size//1024}KB)")
    else:
        warn(f"logo not found: {logo_src}")
    parts = [
        "ULTIMATE FIGHT — CREDITS AND DISCLAIMER\n"
        "========================================\n\n"
        "Ultimate Fight is a non-commercial fan work. It is not affiliated "
        "with, endorsed by, or sponsored by DC Comics, Warner Bros., Marvel, "
        "Disney, Capcom, or Elecbyte. All characters, names, artwork, music "
        "and sounds belong to their respective owners. The stage, "
        "screenpack and audio assets in this project were converted from "
        "the fan-made game \"DC vs. Marvel\" (IKENB / Ikemen GO build) for "
        "private, non-commercial use; original authors are credited below "
        "exactly as in that game's own credit files. Do not sell or "
        "commercially distribute this project or its assets.\n\n",
    ]
    for fname in ("Credits.txt", "README AND CREDITS.txt"):
        src = GAME / fname
        if src.exists():
            parts.append(f"\n{'='*72}\nORIGINAL FILE: {fname}\n{'='*72}\n\n")
            parts.append(src.read_text(errors="ignore"))
        else:
            warn(f"credits file missing: {fname}")
    (PIXI / "CREDITS.txt").write_text("".join(parts))
    print(f"credits: {PIXI/'CREDITS.txt'}")

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stages, skipped = convert_stages()
    convert_screenpack()
    if "--skip-audio" not in sys.argv:
        convert_audio()
    convert_credits_logo()
    print(f"\nDONE: {len(stages)} stages, skipped={skipped}, "
          f"warnings={len(WARNINGS)}")
    for w in WARNINGS:
        print("  warning:", w)

if __name__ == "__main__":
    main()
