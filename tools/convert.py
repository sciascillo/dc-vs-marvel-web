#!/usr/bin/env python3
"""Ultimate Fight converter: MUGEN/Ikemen SFF v2 + AIR -> web atlas PNG + JSON.
Data-driven: add a character by adding it to CHARS and re-running.
Sprites keep original axis; animations keep frame ticks + flip flags.
Only actions listed in ACTIONS are exported (prototype moveset), which
keeps each character atlas small and lazy-loadable.
"""
import io, json, os, re, struct, sys
from PIL import Image

ROOT = os.path.expanduser("~/workspace/dc-vs-marvel-web")
GAME = os.path.join(ROOT, "work/extracted/DC vs. Marvel  IKENB")
OUT = os.path.join(ROOT, "ultimate-fight-js/assets")

# folder, display name, side, accent color, speed, power, projectile color
CHARS = [
    ("Superman", "Superman", "DC", "#2b6cff", 3.2, 1.15, "#ff3b30"),
    ("Batman", "Batman", "DC", "#3a3f4a", 3.4, 1.0, "#ffd94d"),
    ("WonderWoman", "Wonder Woman", "DC", "#c0272d", 3.3, 1.1, "#ffd94d"),
    ("Flash", "Flash", "DC", "#e33", 4.6, 0.9, "#ffe066"),
    ("CaptainAmerica", "Captain America", "Marvel", "#274b9f", 3.3, 1.05, "#dfe9ff"),
    ("Ironman", "Iron Man", "Marvel", "#b8860b", 3.1, 1.1, "#7ee7ff"),
    ("Thor", "Thor", "Marvel", "#5b7fa6", 3.0, 1.2, "#bfe3ff"),
    ("SpiderMan", "Spider-Man", "Marvel", "#c0272d", 3.8, 0.95, "#ffffff"),
]
# action id -> engine name. Standard MUGEN numbering.
ACTIONS = {
    0: "idle", 10: "crouchStart", 11: "crouch", 12: "crouchEnd",
    20: "walkF", 21: "walkB", 40: "jumpStart", 41: "jumpUp",
    42: "jumpF", 43: "jumpB", 47: "land",
    120: "blockStart", 130: "block", 131: "blockHit", 140: "blockEnd",
    150: "blockCrouch", 195: "taunt",
    200: "light", 210: "medium", 220: "heavy",
    230: "lightK", 240: "mediumK", 250: "heavyK",
    400: "crouchAtk", 600: "airAtk",
    1000: "special", 1010: "special2", 1100: "special3",
    3000: "super", 3010: "super2",
    5000: "hurt", 5010: "hurt2", 5020: "hurtCrouch",
    5030: "hurtAir", 5050: "fall", 5070: "bounce", 5110: "lie",
    5120: "getUp", 5150: "ko", 170: "win", 180: "intro", 181: "intro2",
}
# Fallbacks when an action is missing: engine name -> candidate action ids
FALLBACK = {
    "special": [1000, 1010, 1100, 1200, 1300, 220],
    "super": [3000, 3010, 3100, 3200, 250],
    "crouchAtk": [400, 410, 230],
    "airAtk": [600, 610, 200],
    "hurt": [5000, 5010, 5020],
    "fall": [5050, 5030, 5110],
    "ko": [5150, 5110, 5050],
    "win": [170, 181, 195, 0],
    "intro": [180, 181, 195, 0],
}

def u16(b, o): return struct.unpack_from("<H", b, o)[0]
def i16(b, o): return struct.unpack_from("<h", b, o)[0]
def u32(b, o): return struct.unpack_from("<I", b, o)[0]

def rle8(rle, n):
    p = bytearray(n); i = j = 0
    while j < n and i < len(rle):
        d = rle[i]; i += 1; cnt = 1
        if d & 0xC0 == 0x40:
            cnt = d & 0x3F
            if i < len(rle): d = rle[i]; i += 1
        for _ in range(cnt):
            if j < n: p[j] = d; j += 1
    return bytes(p)

def rle5(rle, n):
    p = bytearray(n); i = j = 0
    while j < n and i < len(rle):
        rl = rle[i]; i += 1
        if i >= len(rle): break
        dl = rle[i] & 0x7F; c = 0
        if rle[i] >> 7:
            i += 1
            if i < len(rle): c = rle[i]
        i += 1
        while True:
            if j < n: p[j] = c; j += 1
            rl -= 1
            if rl < 0:
                dl -= 1
                if dl < 0: break
                if i >= len(rle): break
                c = rle[i] & 0x1F; rl = rle[i] >> 5; i += 1
    return bytes(p)

def lz5(rle, n):
    p = bytearray(n); i = j = 0
    if not rle: return bytes(p)
    ct = rle[i]; i += 1; cts = 0; rb = 0; rbc = 0
    while j < n and i < len(rle):
        d = rle[i]; i += 1
        if ct & (1 << cts):
            if d & 0x3F == 0:
                if i + 1 >= len(rle): break
                d = ((d << 2) | rle[i]) + 1; i += 1
                cnt = rle[i] + 2; i += 1
            else:
                rb |= (d & 0xC0) >> rbc; rbc += 2; cnt = d & 0x3F
                if rbc < 8:
                    if i >= len(rle): break
                    d = rle[i] + 1; i += 1
                else:
                    d = rb + 1; rb = 0; rbc = 0
            for _ in range(cnt + 1):
                if j < n and j - d >= 0: p[j] = p[j - d]; j += 1
                elif j < n: j += 1
        else:
            if d & 0xE0 == 0:
                if i >= len(rle): break
                cnt = rle[i] + 8; i += 1
            else:
                cnt = d >> 5; d &= 0x1F
            for _ in range(cnt):
                if j < n: p[j] = d; j += 1
        cts += 1
        if cts >= 8:
            if i >= len(rle): break
            ct = rle[i]; i += 1; cts = 0
    return bytes(p)

class SFF:
    def __init__(self, path):
        self.data = open(path, "rb").read()
        d = self.data
        assert d[:12] == b"ElecbyteSpr\x00", path
        self.ver = d[15]  # verhi
        if self.ver != 2:
            raise ValueError(f"SFF v{self.ver} not supported yet: {path}")
        # header layout per Ikemen GO image.go SffHeader.Read (v2)
        o = 16 + 4 + 16
        self.spr_off, self.n_spr = u32(d, o), u32(d, o + 4)
        self.pal_off, self.n_pal = u32(d, o + 8), u32(d, o + 12)
        self.lofs = u32(d, o + 16)
        self.tofs = u32(d, o + 24)
        self.palettes = []
        for i in range(self.n_pal):
            p = self.pal_off + i * 16
            grp, num, ncols, link = u16(d, p), u16(d, p + 2), u16(d, p + 4), u16(d, p + 6)
            ofs, size = u32(d, p + 8), u32(d, p + 12)
            if size == 0:
                self.palettes.append((grp, num, link, None))
            else:
                raw = d[self.lofs + ofs: self.lofs + ofs + size]
                cols = []
                for k in range(0, len(raw) - 3, 4):
                    r, g, b, a = raw[k], raw[k + 1], raw[k + 2], raw[k + 3]
                    cols.append((r, g, b, 0 if k == 0 else (a or 255)))
                while len(cols) < 256: cols.append((0, 0, 0, 0))
                self.palettes.append((grp, num, link, cols))
        # resolve linked palettes
        for i, (grp, num, link, cols) in enumerate(self.palettes):
            if cols is None:
                src = self.palettes[link][3] if link < len(self.palettes) else None
                self.palettes[i] = (grp, num, link, src or [(0,0,0,0)]*256)
        self.headers = []
        for i in range(self.n_spr):
            p = self.spr_off + i * 28
            grp, num = u16(d, p), u16(d, p + 2)
            w, h = u16(d, p + 4), u16(d, p + 6)
            ax, ay = i16(d, p + 8), i16(d, p + 10)
            link = u16(d, p + 12); fmt = d[p + 14]; depth = d[p + 15]
            ofs, size = u32(d, p + 16), u32(d, p + 20)
            palidx = u16(d, p + 24); flags = u16(d, p + 26)
            ofs += self.tofs if flags & 1 else self.lofs
            self.headers.append(dict(grp=grp, num=num, w=w, h=h, ax=ax, ay=ay,
                                     link=link, fmt=fmt, depth=depth,
                                     ofs=ofs, size=size, pal=palidx))
        self.by_key = {}
        for i, hd in enumerate(self.headers):
            self.by_key.setdefault((hd["grp"], hd["num"]), i)
        self._cache = {}

    def sprite(self, grp, num):
        """Return (PIL RGBA image, axis x, axis y) or None."""
        key = (grp, num)
        if key in self._cache: return self._cache[key]
        idx = self.by_key.get(key)
        if idx is None:
            self._cache[key] = None; return None
        hd = self.headers[idx]
        seen = set()
        while hd["size"] == 0 and hd["link"] < len(self.headers) and hd["link"] not in seen:
            seen.add(hd["link"]); hd = self.headers[hd["link"]]
        if hd["size"] == 0 or hd["w"] == 0 or hd["h"] == 0:
            self._cache[key] = None; return None
        d = self.data; raw = d[hd["ofs"]: hd["ofs"] + hd["size"]]
        img = None
        try:
            if hd["fmt"] == 0:  # raw
                if hd["depth"] == 8:
                    img = self._indexed(raw[:hd["w"]*hd["h"]], hd)
                elif hd["depth"] in (24, 32):
                    mode = "RGB" if hd["depth"] == 24 else "RGBA"
                    img = Image.frombytes(mode, (hd["w"], hd["h"]), raw).convert("RGBA")
            elif hd["fmt"] in (2, 3, 4):
                body = raw[4:]
                n = hd["w"] * hd["h"]
                px = {2: rle8, 3: rle5, 4: lz5}[hd["fmt"]](body, n)
                img = self._indexed(px, hd)
            elif hd["fmt"] in (10, 11, 12):
                body = raw[4:] if raw[4:8] == b"\x89PNG" else raw
                # PNG data may start right at ofs+4 per Ikemen readV2 seek
                if b"\x89PNG" in raw[:8]:
                    body = raw[raw.index(b"\x89PNG"):]
                img = Image.open(io.BytesIO(body)).convert("RGBA")
        except Exception as e:
            print(f"  ! sprite {grp},{num} fmt{hd['fmt']}: {e}", file=sys.stderr)
            img = None
        if img is not None:
            bbox = img.getbbox()
            if bbox and bbox != (0, 0, img.width, img.height):
                img = img.crop(bbox)
                hd = dict(hd, ax=hd["ax"] - bbox[0], ay=hd["ay"] - bbox[1])
        res = (img, hd["ax"], hd["ay"]) if img is not None else None
        self._cache[key] = res
        return res

    def _indexed(self, px, hd):
        pal = self.palettes[hd["pal"]][3] if hd["pal"] < len(self.palettes) else [(0,0,0,0)]*256
        img = Image.new("RGBA", (hd["w"], hd["h"]))
        img.putdata([pal[b] if b < len(pal) else (0,0,0,0) for b in px[:hd["w"]*hd["h"]]])
        return img


class SFFv1:
    """Minimal SFF v1 reader (PCX sprites) for stages."""
    def __init__(self, path):
        self.data = open(path, "rb").read(); d = self.data
        n, first = struct.unpack_from("<II", d, 20)
        self.headers = []; o = first; prev_pal = None
        for i in range(n):
            if o + 32 > len(d): break
            nxt, length, ax, ay, grp, num, prev = struct.unpack_from("<IIhhHHH", d, o)
            same = d[o + 18]
            self.headers.append(dict(grp=grp, num=num, ax=ax, ay=ay, ofs=o + 32,
                                     size=length, link=prev, same=same))
            if not nxt: break
            o = nxt
        self.by_key = {}
        for i, hd in enumerate(self.headers):
            self.by_key.setdefault((hd["grp"], hd["num"]), i)
        self._cache = {}; self._pal = {}
    def sprite(self, grp, num):
        key = (grp, num)
        if key in self._cache: return self._cache[key]
        idx = self.by_key.get(key)
        if idx is None:
            self._cache[key] = None; return None
        hd = self.headers[idx]; seen = set()
        while hd["size"] == 0 and hd["link"] < len(self.headers) and hd["link"] not in seen:
            seen.add(hd["link"]); hd = self.headers[hd["link"]]
        if hd["size"] == 0:
            self._cache[key] = None; return None
        try:
            im = Image.open(io.BytesIO(self.data[hd["ofs"]:hd["ofs"] + hd["size"]]))
            im.load()
            pal = im.getpalette()
            rgba = im.convert("RGBA")
            # color 0 transparent
            px = im.tobytes(); alpha = bytes(0 if b == 0 else 255 for b in px)
            rgba.putalpha(Image.frombytes("L", im.size, alpha))
            bbox = rgba.getbbox()
            ax, ay = hd["ax"], hd["ay"]
            if bbox:
                rgba = rgba.crop(bbox); ax -= bbox[0]; ay -= bbox[1]
            res = (rgba, ax, ay)
        except Exception as e:
            print(f"  ! v1 sprite {grp},{num}: {e}", file=sys.stderr); res = None
        self._cache[key] = res; return res

def open_sff(path):
    with open(path, "rb") as f: head = f.read(16)
    return SFFv1(path) if head[15] == 1 else SFF(path)

def parse_air(path):
    actions = {}; cur = None
    for line in open(path, errors="ignore"):
        line = line.split(";")[0].strip()
        m = re.match(r"\[Begin Action (\d+)\]", line)
        if m:
            cur = int(m.group(1)); actions[cur] = []; continue
        if cur is None or not line: continue
        if line.lower().startswith(("clsn", "loopstart")):
            if line.lower().startswith("loopstart") and actions[cur]:
                actions[cur][-1]["loop"] = True
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 5:
            try:
                grp, num, ox, oy, ticks = (int(float(parts[i])) for i in range(5))
            except ValueError:
                continue
            flip = parts[5].upper() if len(parts) > 5 else ""
            actions[cur].append(dict(grp=grp, num=num, ox=ox, oy=oy,
                                     ticks=max(1, ticks) if ticks > 0 else 60,
                                     flipH="H" in flip, flipV="V" in flip))
    return actions

def pack_atlas(items, max_w=2048):
    """items: list of (key, image). Simple shelf packing. Returns (atlas, {key:(x,y,w,h)})."""
    items = sorted(items, key=lambda kv: -kv[1].height)
    x = y = shelf_h = 0; placed = {}
    for key, img in items:
        if x + img.width + 1 > max_w:
            x = 0; y += shelf_h + 1; shelf_h = 0
        placed[key] = (x, y, img.width, img.height)
        x += img.width + 1; shelf_h = max(shelf_h, img.height)
    atlas = Image.new("RGBA", (max_w, y + shelf_h + 1), (0, 0, 0, 0))
    for key, img in items:
        atlas.paste(img, placed[key][:2])
    # trim empty right/bottom
    bbox = atlas.getbbox()
    if bbox: atlas = atlas.crop((0, 0, bbox[2], bbox[3]))
    return atlas, placed

def convert_char(folder, name, side, color, speed, power, proj):
    d = os.path.join(GAME, "chars", folder)
    files = os.listdir(d)
    def find(ext, prefer=None):
        cands = [f for f in files if f.lower().endswith(ext)]
        if prefer:
            for f in cands:
                if f.lower() == prefer.lower(): return os.path.join(d, f)
        cands.sort(key=lambda f: os.path.getsize(os.path.join(d, f)), reverse=True)
        return os.path.join(d, cands[0]) if cands else None
    sff = SFF(find(".sff", folder + ".sff"))
    actions = parse_air(find(".air"))
    # choose actions
    chosen = {}
    for aid, ename in ACTIONS.items():
        if aid in actions and actions[aid]:
            chosen.setdefault(ename, aid)
    for ename, cands in FALLBACK.items():
        if ename not in chosen:
            for aid in cands:
                if aid in actions and actions[aid]:
                    chosen[ename] = aid; break
    # collect sprites
    needed = {}
    anims = {}
    for ename, aid in chosen.items():
        frames = []
        for fr in actions[aid][:28]:
            spr = sff.sprite(fr["grp"], fr["num"])
            if spr is None: continue
            img, ax, ay = spr
            if img.width > 520 or img.height > 520:  # skip giant FX frames
                continue
            key = f'{fr["grp"]}_{fr["num"]}'
            needed[key] = img
            frames.append(dict(s=key, ax=ax, ay=ay, ox=fr["ox"], oy=fr["oy"],
                               t=fr["ticks"], fh=fr["flipH"], fv=fr["flipV"]))
        if frames: anims[ename] = frames
    # portrait 9000,0 / 9000,1 and select face 9001
    portraits = {}
    for label, (g, n) in {"portrait": (9000, 0), "portraitBig": (9000, 1), "face": (9001, 0)}.items():
        spr = sff.sprite(g, n)
        if spr:
            img, ax, ay = spr
            if img.width <= 800 and img.height <= 800:
                key = f"p_{label}"; needed[key] = img; portraits[label] = key
    atlas, placed = pack_atlas(list(needed.items()))
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    os.makedirs(os.path.join(OUT, "chars"), exist_ok=True)
    atlas_path = os.path.join(OUT, "chars", slug + ".png")
    atlas.save(atlas_path, optimize=True)
    sprites = {k: list(v) for k, v in placed.items()}
    manifest = dict(id=slug, name=name, side=side, color=color, speed=speed,
                    power=power, proj=proj, atlas=f"assets/chars/{slug}.png",
                    sprites=sprites, anims=anims, portraits=portraits)
    with open(os.path.join(OUT, "chars", slug + ".json"), "w") as f:
        json.dump(manifest, f)
    print(f"{name}: {len(anims)} anims, {len(sprites)} sprites, "
          f"atlas {atlas.width}x{atlas.height} {os.path.getsize(atlas_path)//1024}KB, "
          f"missing={[e for e in ACTIONS.values() if e not in anims]}")
    return slug

STAGES = [
    ("Metropolisroof", "Metropolis Rooftop"),
    ("Gotham-City", "Gotham City"),
    ("Asgard_Bifrost", "Asgard Bifrost"),
    ("OanMoon", "Oa Moon"),
]

def convert_stage(base, name):
    sff_path = os.path.join(GAME, "stages", base + ".sff")
    def_path = os.path.join(GAME, "stages", base + ".def")
    if not os.path.exists(sff_path):
        print("stage missing", base); return None
    sff = open_sff(sff_path)
    # parse BG layers from def (normal type only), in order
    layers = []
    if os.path.exists(def_path):
        sec = None
        for line in open(def_path, errors="ignore"):
            line = line.split(";")[0].strip()
            m = re.match(r"\[(BG[^\]]*)\]", line, re.I)
            if m:
                sec = dict(type="normal", start=(0, 0), tile=(0, 0), layerno=0)
                layers.append(sec); continue
            if line.startswith("["):
                sec = None; continue
            if sec is None or "=" not in line: continue
            k, v = [x.strip() for x in line.split("=", 1)]
            k = k.lower()
            if k == "type": sec["type"] = v.lower()
            elif k == "spriteno":
                try: sec["spr"] = tuple(int(x) for x in v.split(",")[:2])
                except ValueError: pass
            elif k == "start":
                try: sec["start"] = tuple(float(x) for x in v.split(",")[:2])
                except ValueError: pass
            elif k == "tile":
                try: sec["tile"] = tuple(int(float(x)) for x in v.split(",")[:2])
                except ValueError: pass
            elif k == "layerno":
                try: sec["layerno"] = int(v)
                except ValueError: pass
            elif k == "trans": sec["trans"] = v.lower()
    W, H, S = 1280, 720, 3.0  # stage coords are 320x240-ish, floor zoffset~210
    canvas = Image.new("RGBA", (W, H), (16, 20, 40, 255))
    drawn = 0
    for sec in layers:
        if sec.get("type") != "normal" or "spr" not in sec: continue
        if sec.get("layerno", 0) > 0: continue  # foreground layers skip in still
        spr = sff.sprite(*sec["spr"])
        if not spr: continue
        img, ax, ay = spr
        if img.width < 8 or img.height < 8: continue
        nw, nh = int(img.width * S), int(img.height * S)
        if nw > 4200 or nh > 2600: continue
        simg = img.resize((nw, nh), Image.NEAREST)
        # MUGEN: sprite axis at screen center + start (240p coords, y from top
        # with floor at zoffset); approximate with center x, start y scaled.
        cx = W // 2 + int(sec["start"][0] * S) - int(ax * S)
        cy = int(sec["start"][1] * S) - int(ay * S) + int(H * 0.12)
        xs = [cx]
        if sec["tile"][0]:
            step = nw
            x = cx
            while x - step > -nw: x -= step; xs.append(x)
            x = cx
            while x + step < W: x += step; xs.append(x)
        for x in xs:
            if x + nw < 0 or x > W or cy + nh < 0 or cy > H: continue
            canvas.alpha_composite(simg, (x, cy))
        drawn += 1
        if drawn >= 26: break
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    path = os.path.join(OUT, "stages", slug + ".jpg")
    canvas.convert("RGB").save(path, quality=84)
    print(f"stage {name}: {drawn} layers {os.path.getsize(path)//1024}KB")
    return dict(id=slug, name=name, img=f"assets/stages/{slug}.jpg")

if __name__ == "__main__":
    os.makedirs(os.path.join(OUT, "stages"), exist_ok=True)
    roster = []
    only = sys.argv[1:] or None
    for args in CHARS:
        if only and args[0] not in only: continue
        roster.append(convert_char(*args))
    stages = [s for s in (convert_stage(*s) for s in STAGES) if s]
    with open(os.path.join(OUT, "roster.json"), "w") as f:
        json.dump(dict(chars=roster, stages=stages), f)
    print("roster", roster)
