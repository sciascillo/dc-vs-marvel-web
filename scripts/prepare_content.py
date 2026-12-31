#!/usr/bin/env python3
"""Prepare lightened DC vs Marvel content overlay for Ikemen GO WASM (fiiight).
Downloads original archive, verifies SHA-256, extracts, applies compatibility
+ lightening patches learned runs #1-24, writes overlay into fiiight/content/.
Usage: prepare_content.py <fiiight_dir>
"""
import hashlib, os, re, shutil, subprocess, sys, urllib.request, pathlib
URL="https://www.mediafire.com/file/tmpni9uv3k77cbl/DC_vs._Marvel__IKENB.rar/file"
SIZE=735959583; SHA="b65fa0c79e5396d1d88e7b6ae3b809fd81ec3a2bbf35360a212a890e0b39e606"
fiiight=pathlib.Path(sys.argv[1]).resolve(); work=pathlib.Path("work-dl").resolve(); work.mkdir(exist_ok=True)
assert work not in fiiight.parents and fiiight not in work.parents, f"work-dl {work} overlaps fiiight {fiiight}"
rar=work/"game.rar"
if not rar.exists() or rar.stat().st_size!=SIZE:
    # MediaFire direct link resolution (same approach as original download script)
    import http.cookiejar
    cj=http.cookiejar.CookieJar(); op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders=[("User-Agent","Mozilla/5.0")]
    html=op.open(URL).read().decode("utf-8","ignore")
    m=re.search(r'href="(https://download[^"]+)"',html) or re.search(r'"(https://download[^"]+\.rar[^"]*)"',html)
    if not m: sys.exit("MediaFire direct link not found")
    with op.open(m.group(1)) as r, open(rar,"wb") as f: shutil.copyfileobj(r,f,1<<20)
assert rar.stat().st_size==SIZE, rar.stat().st_size
h=hashlib.sha256(rar.read_bytes()).hexdigest(); assert h==SHA,h
shutil.rmtree(work/"x",ignore_errors=True)  # fresh extraction, no stale/duplicate tree
subprocess.run(["unrar","x","-o+","-idq",str(rar),str(work/"x")+"/"],check=True)
roots=[p for p in (work/"x").iterdir() if p.is_dir()]; assert len(roots)==1,roots
game=roots[0]; out=fiiight/"content"
if out.exists(): shutil.rmtree(out)
out.mkdir(parents=True)
# Lighten: only runtime dirs; drop exe/lib/video/previews/backups/demo motif/intro
for d in ["chars","data","stages","sound","font","external"]:
    shutil.copytree(game/d,out/d)
for junk in ["data/VSelect_backups","data/_select_backup_original","data/ikemen1","data/Intro","video","external/icons"]:
    shutil.rmtree(out/junk,ignore_errors=True)
# Boot storyboards are blanked below, so their assets are dead weight at boot
for junk in ["data/intro.sff","data/intro.def","data/catapult.mp3"]:
    (out/junk).unlink(missing_ok=True)
for p in out.rglob("*"):
    if p.is_file() and p.suffix.lower() in {".exe",".dll",".bak",".spv",".ico"}: p.unlink()
for name in ["Credits.txt","README AND CREDITS.txt"]:
    if (game/name).exists(): shutil.copy(game/name,out/"data"/name)
# config: original motif/resolution, fast boot, responsive UI
cfg=(game/"save/config.ini").read_text(errors="ignore")
def set_cfg(cfg,key,val):
    if re.search(rf"(?m)^{key}\s*=",cfg):
        return re.sub(rf"(?m)^{key}\s*=.*",f"{key} = {val}",cfg,count=1)
    return cfg.rstrip()+"\n"+f"{key} = {val}\n"
# BootLoadingMode=2: menus immediately, assets stream in background/on demand.
# (0 would preload every portrait/palette/stage preview before the menu.)
# fixed5: BootLoadingMode=1 waits for portrait/palette/stage preload before
# select (mode 2 + disabled queue left 31/42 portraits blank and stale
# highlight sprite/label mismatches). Debug overlay off, lighter rendering
# for WASM FPS (no model shadows/interpolation, capped explods/helpers).
for k,v in [("Motif","data/system.def"),("BootLoadingMode","1"),
            ("GameWidth","960"),("GameHeight","720"),("UiRepeatDelay","8"),("UiRepeatRate","2"),
            ("Difficulty","4"),("ButtonAssist","0"),
            ("AllowDebugMode","0"),("AllowDebugKeys","0"),("RendererDebugMode","0"),
            ("GameSpeed","0"),("Framerate","60"),("VSync","0"),
            ("EnableModelShadow","0"),("TickInterpolation","0"),
            ("AfterImageMax","128"),("ExplodMax","128"),("HelperMax","32"),
            ("ProjectileMax","64"),("PaletteMax","16"),("TextMax","64"),
            ("VsScreenLoading","1"),("TurnsLoading","1"),("SampleRate","22050"),
            ("RGBSpriteBilinearFilter","0"),("WindowScaleMode","0"),
            ("FightAspectWidth","4"),("FightAspectHeight","3"),("KeepAspect","1")]:
    cfg=set_cfg(cfg,k,v)
# Remap keys section-aware: P1 arrows + A/S/D/Q/W/E, Enter=Start;
# P2 numpad (no overlap with P1 letters).
def set_key(cfg,section,key,val):
    pat=rf"(?ms)(^\[{section}\].*?^{key}\s*=)[^\n]*"
    if re.search(pat,cfg): return re.sub(pat,rf"\g<1> {val}",cfg,count=1)
    return cfg
for k,v in [("up","UP"),("down","DOWN"),("left","LEFT"),("right","RIGHT"),
            ("a","a"),("b","s"),("c","d"),("x","q"),("y","w"),("z","e"),("start","RETURN")]:
    cfg=set_key(cfg,"Keys_P1",k,v)
for k,v in [("up","KP_8"),("down","KP_5"),("left","KP_4"),("right","KP_6"),
            ("a","KP_1"),("b","KP_2"),("c","KP_3"),("x","KP_7"),("y","KP_9"),("z","KP_0"),("start","r"),
            ("d","KP_DIVIDE"),("w","KP_MULTIPLY"),("menu","KP_MINUS")]:
    cfg=set_key(cfg,"Keys_P2",k,v)
assert re.search(r"(?m)^BootLoadingMode\s*=\s*1\s*$",cfg), "BootLoadingMode!=1 in shipped config"
assert re.search(r"(?m)^AllowDebugMode\s*=\s*0\s*$",cfg), "debug mode still allowed"
assert re.search(r"(?m)^Difficulty\s*=\s*4\s*$",cfg), "AILevel/Difficulty != 4 in shipped config"
(out/"save").mkdir(exist_ok=True); (out/"save/config.ini").write_text(cfg)
def patch(path,fn):
    p=out/path
    if p.exists():
        t=p.read_text(errors="ignore"); p.write_text(fn(t))
# system.def: merge default motif *.key bindings from system.base.def (run #17:
# screenpack defines none, pinned engine does not fill defaults -> start.lua:3395
# nil .key). Insert each missing key at end of its same-named section.
def merge_motif_keys(t):
    base=out/"data/system.base.def"
    if not base.exists(): return t
    section=None; wanted={}
    for line in base.read_text(errors="ignore").splitlines():
        m=re.match(r"\s*\[([^\]]+)\]",line)
        if m: section=m.group(1).strip().lower(); continue
        if section and re.match(r"\s*[\w.]+\.key\s*=",line):
            wanted.setdefault(section,[]).append(line.strip())
    have=set(); _sec=None
    for _l in t.splitlines():
        _m=re.match(r"\s*\[([^\]]+)\]",_l)
        if _m: _sec=_m.group(1).strip().lower(); continue
        _m=re.match(r"\s*([\w.]+\.key)\s*=",_l)
        if _m and _sec: have.add((_sec,_m.group(1).strip().lower()))
    lines=t.splitlines(); out_lines=[]; cur=None; inserted=set()
    def flush(sec):
        for kv in wanted.get(sec,[]):
            name=kv.split("=")[0].strip().lower()
            if (sec,name) not in have and (sec,name) not in inserted:
                out_lines.append(kv); inserted.add((sec,name))
    for line in lines:
        m=re.match(r"\s*\[([^\]]+)\]",line)
        if m:
            if cur: flush(cur)
            cur=m.group(1).strip().lower()
        out_lines.append(line)
    if cur: flush(cur)
    for sec,kvs in wanted.items():  # sections absent from screenpack: append whole
        missing=[kv for kv in kvs if (sec,kv.split("=")[0].strip().lower()) not in have|inserted]
        if missing:
            out_lines.append(f"[{sec.title()}]"); out_lines.extend(missing)
            inserted|={(sec,kv.split("=")[0].strip().lower()) for kv in missing}
    return "\n".join(out_lines)+"\n"
# system.def: no boot storyboards (fast), team mode names, all title items, Enter confirms
def sysdef(t):
    t=merge_motif_keys(t)
    t=re.sub(r"(?mi)^\s*(logo|intro)\.storyboard\s*=.*",r"\1.storyboard =",t)
    t=re.sub(r"(?mi)^\s*teammenu\.itemname\.single\s*=.*","teammenu.itemname.single = Single",t)
    t=re.sub(r"(?mi)^\s*teammenu\.itemname\.simul\s*=.*","teammenu.itemname.simul = Simul",t)
    t=re.sub(r"(?mi)^\s*teammenu\.itemname\.turns\s*=.*","teammenu.itemname.turns = Turns",t)
    t=re.sub(r"(?mi)^\s*teammenu\.itemname\.tag\s*=.*","teammenu.itemname.tag = Tag",t)
    # Title menu fit inside 240p localcoord (OPTIONS/QUIT were cropped):
    t=re.sub(r"(?mi)^\s*menu\.pos\s*=.*","menu.pos = 159,124",t)
    t=re.sub(r"(?mi)^\s*menu\.item\.spacing\s*=.*","menu.item.spacing = 0, 13",t)
    t=re.sub(r"(?mi)^\s*menu\.window\.visibleitems\s*=.*","menu.window.visibleitems = 7",t)
    # done.key values are BUTTON names (a/b/c/x/y/z/s/m), not keyboard keys:
    # Enter is the Start button "s" (Keys_P1 start=RETURN). "return" was a no-op.
    def done_s(m):
        vals=[v.strip() for v in m.group(2).split(",") if v.strip() and v.strip().lower()!="return"]
        if "s" not in vals: vals.append("s")
        return m.group(1)+", ".join(vals)
    t=re.sub(r"(?mi)^(\s*[\w.]*\.done\.key\s*=\s*)(.*)$",done_s,t)
    # fixed6: palmenu.done must NOT contain s (s = palmenu.random.key; Enter
    # would randomize palette instead of cleanly confirming). Enter confirms
    # fighter via f_btnPalNo patch below, palette via A-S-D-Q-W-E buttons.
    t=re.sub(r"(?mi)^(\s*p[12]\.palmenu\.done\.key\s*=\s*).*$",r"\g<1>a, b, c, x, y, z",t)
    # fixed6: explicit select/team done keys (merged defaults alone left
    # Enter/A confirm unreliable in pinned motif schema).
    for _k in ["done.key","p1.teammenu.done.key","p2.teammenu.done.key"]:
        t=re.sub(rf"(?mi)^(\s*{re.escape(_k)}\s*=\s*).*$",rf"\g<1>a, b, c, x, y, z, s",t)
    # fixed6: name labels. Pinned schema defaults name.num=0 (names never
    # drawn) and screenpack sets name.font=-1. Set font/offset/num/spacing.
    def set_sys(t,key,val):
        if re.search(rf"(?mi)^\s*{re.escape(key)}\s*=",t):
            return re.sub(rf"(?mi)^\s*{re.escape(key)}\s*=.*",f"{key} = {val}",t,count=1)
        # absent (name.num, footer.* in screenpack): insert at end of its
        # section so pinned motif schema actually reads it.
        sec="Title Info" if key.startswith("footer.") else "Select Info"
        pat=rf"(?ms)(^\[{sec}\].*?)(?=^\[|\Z)"
        if re.search(pat,t):
            return re.sub(pat,rf"\g<1>{key} = {val}\n",t,count=1)
        return t+f"\n[{sec}]\n{key} = {val}\n"
    for _k,_v in [("p1.name.font","2,0,1"),("p1.name.offset","10,138"),
                  ("p1.name.scale","0.6,0.6"),("p1.name.num","3"),
                  ("p1.name.spacing","0,10"),("p1.name.layerno","2"),
                  ("p2.name.font","2,1,-1"),("p2.name.offset","310,138"),
                  ("p2.name.scale","0.6,0.6"),("p2.name.num","3"),
                  ("p2.name.spacing","0,10"),("p2.name.layerno","2"),
                  # 42 fighters + randomselect needs 43 cells: 4th row keeps
                  # the 3x14 DC/Marvel layout intact (was 41 + random).
                  ("rows","4"),("columns","14"),("pos","10,166"),
                  ("cell.size","20,16"),("showEmptyBoxes","1"),
                  ("moveOverEmptyBoxes","1"),("cell.random.spr","151,0"),
                  ("cell.random.scale","0.25,0.25"),("cell.random.switchtime","4"),
                  ("title.offset","160,16"),("stage.pos","160,32"),("cell.spacing","1,1"),
                  # attract/demo HUD + no debug info
                  ("fight.bars.display","1"),("debuginfo","0"),
                  # motif debug footer overlapped logo/menu: blank it
                  ("footer.title.text",""),("footer.info.text",""),
                  ("footer.version.text",""),("footer.overlay.alpha","0, 0"),
                  ("footer.title.font","-1,0,0"),("footer.info.font","-1,0,0"),
                  ("footer.version.font","-1,0,0")]:
        t=set_sys(t,_k,_v)
    # fixed7 VS: single name per side (num=3 duplicated team names), faster VS
    def vs_patch(t):
        m=re.search(r"(?ms)(^\[VS Screen\].*?)(?=^\[|\Z)",t)
        if not m: return t
        s=m.group(1)
        s=re.sub(r"(?mi)^\s*time\s*=.*","time = 90",s,count=1)
        for k,v in [("p1.name.num","1"),("p2.name.num","1"),
                    ("p1.name.offset","8,44"),("p2.name.offset","312,44"),
                    ("p1.name.scale","0.55,0.55"),("p2.name.scale","0.55,0.55")]:
            if re.search(rf"(?mi)^\s*{re.escape(k)}\s*=",s):
                s=re.sub(rf"(?mi)^\s*{re.escape(k)}\s*=.*",f"{k} = {v}",s,count=1)
            else: s+=f"{k} = {v}\n"
        return t[:m.start(1)]+s+t[m.end(1):]
    t=vs_patch(t)
    # shorter fades (long transitions dropped inputs)
    t=re.sub(r"(?mi)^\s*fade(in|out)\.time\s*=\s*(1[0-9]|[2-9][0-9]+)\s*$",r"fade\1.time = 3",t)
    return t
patch("data/system.def",sysdef)
# select.def: drop missing stages, normalize backslashes
def sel(t):
    t=t.replace("\\","/")
    lines=[l for l in t.splitlines() if "Shadowland" not in l and "sinisterlair" not in l]
    # fixed6: exactly one randomselect, after all fighters. With 42 fighters
    # in a 3x14 grid the random cell displaced the 42nd portrait (41+random);
    # sysdef now uses 4 rows so all 42 + random are visible/selectable.
    lines=[l for l in lines if l.strip().lower()!="randomselect"]
    out=[]; inserted=False
    for l in lines:
        if not inserted and re.match(r"\s*\[(ExtraStages|Options)\]",l):
            out.append("randomselect"); inserted=True
        out.append(l)
    if not inserted: out.append("randomselect")
    return "\n".join(out)+"\n"
patch("data/select.def",sel)
# ZSS compat with pinned engine: drop reversal block using inRunState; mugenVersion(major)->1.1 style float checks
def zss(t):
    t=re.sub(r"mugenVersion\(major\)\s*=\s*0","mugenVersion < 1",t)
    t=re.sub(r"mugenVersion\(major\)\s*=\s*1","mugenVersion >= 1",t)
    t=re.sub(r"mugenVersion\(major\)\s*!=\s*1","mugenVersion < 1",t)
    t=re.sub(r"ikemenVersion\(major\)\s*=\s*0","ikemenVersion < 1",t)
    t=re.sub(r"ikemenVersion\(minor\)\s*=\s*0","ikemenVersion < 1",t)
    return t
for p in (out/"data").glob("*.zss"): p.write_text(zss(p.read_text(errors="ignore")))
# fixed7: remove WHOLE reversal block brace-balanced. Line-dropping only
# inRunState/runState lines left orphan closures -> system.zss:35
# "Unexpected closure }" after VS. Drop from its opening if to matching }.
sp=out/"data/system.zss"
if sp.exists():
    lines=sp.read_text(errors="ignore").splitlines()
    out_lines=[]; i=0; dropped=0
    while i < len(lines):
        if "inRunState" in lines[i] or "runState" in lines[i]:
            # walk back in out_lines to enclosing "if !isHelper && pauseTime = 0 {"
            j=len(out_lines)-1
            while j>=0 and not re.match(r"\s*if\s+!isHelper\s+&&\s+pauseTime\s*=\s*0\s*\{",out_lines[j]):
                j-=1
            assert j>=0, "reversal block opening not found in system.zss"
            # depth at opening, then consume input until balanced
            depth=sum(l.count("{")-l.count("}") for l in out_lines[j:])
            del out_lines[j:]; dropped+=1
            while i < len(lines) and depth>0:
                depth+=lines[i].count("{")-lines[i].count("}"); i+=1
            assert depth==0, "reversal block unbalanced in system.zss"
            continue
        out_lines.append(lines[i]); i+=1
    assert dropped>=1, "reversal block not dropped from system.zss"
    sp.write_text("\n".join(out_lines)+"\n")
# fixed7 assert: no orphan closure / unbalanced braces in any shipped .zss
for zp in (out/"data").glob("*.zss"):
    zt=zp.read_text(errors="ignore")
    assert "inRunState" not in zt and "runState" not in zt, f"{zp.name}: runState remains"
    depth=0
    for ln,line in enumerate(zt.splitlines(),1):
        code=line.split("#",1)[0]
        depth+=code.count("{")-code.count("}")
        assert depth>=0, f"{zp.name}:{ln} orphan closure }}"
    assert depth==0, f"{zp.name}: unbalanced braces depth={depth}"
# Stage defs: spr/model must be the BARE filename. The engine resolves them
# relative to the stage def's own directory first (stage.go LoadFile dirs
# [def, "", "data/"] -> SearchFile tries stages/<spr>), so spr=stages/X.sff
# opens stages/stages/X.sff. The old regex prefixed every spr (its [^\s]*
# swallowed the slash in already-prefixed values), producing exactly that
# double prefix for the 10 defs that shipped with stages/ already on them.
# Originals are mixed (17 bare, 10 stages/-prefixed): normalize all to bare.
bad=out/"stages/NewYorkA.D..sff"
if bad.exists(): bad.rename(out/"stages/NewYorkAD.sff")
def bare_ref(m):
    v=m.group(2).strip().strip("\"'")
    v=re.sub(r"(?i)^(stages/)+","",v)          # strip any repeated prefix
    return m.group(1)+pathlib.PurePosixPath(v).name
missing=[]
for p in (out/"stages").glob("*.def"):
    t=p.read_text(errors="ignore").replace("\\","/")
    t=t.replace("NewYorkA.D..sff","NewYorkAD.sff")
    t=re.sub(r"(?mi)^(\s*(?:spr|model)\s*=\s*)(\S+)",bare_ref,t)
    def bg(m):
        f=m.group(2).strip()
        return m.group(0) if (out/f).exists() or (out/"sound"/pathlib.Path(f).name).exists() else m.group(1)
    t=re.sub(r"(?mi)^(\s*bgmusic\s*=\s*)(\S+)",bg,t)
    p.write_text(t)
    for m in re.finditer(r"(?mi)^\s*(?:spr|model)\s*=\s*(\S+)",t):
        ref=m.group(1)
        if "/" in ref or not (out/"stages"/ref).is_file():
            missing.append(f"{p.name}: {ref}")
assert not missing, "stage spr/model refs broken: "+", ".join(missing)
# Lua guards: game scripts newer than pinned fiiight engine bindings (runs #6-20)
for rel in ["external/script/main.lua","external/script/start.lua","external/script/options.lua"]:
    p=out/rel
    if not p.exists(): continue
    t=p.read_text(errors="ignore")
    t=t.replace("\tstartPreloads()","\tif startPreloads then startPreloads() end")
    # fixed5: keep queueAllPreloadsLow ENABLED with BootLoadingMode=1 so all
    # 42 portraits load before select (disabling it left blank/stale cells).
    t=t.replace("not motifIsInherited(offsetKey)","not (motifIsInherited and motifIsInherited(offsetKey))")
    t=t.replace("local path = resolveCharDef(def)","local path = resolveCharDef and resolveCharDef(def) or def")
    t=t.replace("local path = resolveStageDef(def)","local path = resolveStageDef and resolveStageDef(def) or def")
    t=t.replace("if resolveStageDef(flags['-s']) ~= nil then","if (resolveStageDef and resolveStageDef(flags['-s']) or flags['-s']) ~= nil then")
    t=t.replace("animSetTrans(a, params.trans, params.alpha[1], params.alpha[2])",
                "if animSetTrans and params.alpha then animSetTrans(a, params.trans, params.alpha[1], params.alpha[2]) end")
    t=t.replace("motif.select_info['p' .. side].teammenu.cancel.key","motif.select_info.cancel.key")
    t=t.replace("motif.select_info.stage.previous.key","motif.select_info.cell.left.key")
    t=t.replace("motif.select_info.stage.next.key","motif.select_info.cell.right.key")
    t=t.replace("motif.select_info.stage.skip.previous.key","motif.select_info.cell.up.key")
    t=t.replace("motif.select_info.stage.skip.next.key","motif.select_info.cell.down.key")
    # fixed6: AILevel default stays 4 (options.lua reset wrote 5)
    t=t.replace("modifyGameOption('Options.Difficulty', 5)","modifyGameOption('Options.Difficulty', 4)")
    # fixed6: Enter (start/s alone) confirms fighter as palette 1; holding
    # start + attack still selects palettes 7-12 via the /s branch.
    t=t.replace("function main.f_btnPalNo(p)\n\tlocal s = 0\n\tif commandGetState(p, '/s') then s = 6 end",
                "function main.f_btnPalNo(p)\n\tlocal s = 0\n\tif commandGetState(p, '/s') then s = 6 end\n\tif s == 0 and commandGetState(p, 's') then return 1 end -- fixed6 Enter confirms")
    # fixed6: confirm is never dropped waiting for preload (portraits load
    # progressively; highlighted char/stage materializes on demand instead).
    t=t.replace("preloadReady = state == 'ready'","preloadReady = true -- fixed6 confirm not gated on preload")
    # fixed6: shorter post-confirm delay + lighter preload work per select
    # frame so inputs are not dropped during transitions.
    t=t.replace("math.min(120, math.max(start.p[side].screenDelay, animGetLength(st.face_data)))",
                "math.min(24, math.max(start.p[side].screenDelay, animGetLength(st.face_data)))")
    t=t.replace("math.min(120, math.max(start.p[side].screenDelay, animGetLength(st.face2_data)))",
                "math.min(24, math.max(start.p[side].screenDelay, animGetLength(st.face2_data)))")
    t=t.replace("math.min(120, math.max(start.p[side].screenDelay, animGetLength(a)))",
                "math.min(24, math.max(start.p[side].screenDelay, animGetLength(a)))")
    t=t.replace("main.f_preloadTick(4)","main.f_preloadTick(2) -- fixed6 input responsiveness")
    t=re.sub(r"(?m)^(\s*)a = animPrepare\(a\)$",r"\1a = animPrepare(a, ref)",t)
    # Portrait anim numeric vs list (run #7 main.lua:763 ipairs number) +
    # nil params (run #12 f_animSprLookups/f_sprList): normalize/guard.
    t=t.replace("local function f_animList(anims)\n\tlocal t = {}\n\tfor _, a in ipairs(anims) do",
                "local function f_animList(anims)\n\tlocal t = {}\n"
                "\tif type(anims) == 'number' then anims = {anims} end\n"
                "\tif type(anims) ~= 'table' then return t end\n"
                "\tfor _, a in ipairs(anims) do")
    t=t.replace("function main.f_sprList(params)\n\tlocal t = {}\n\tlocal spr = params.spr",
                "function main.f_sprList(params)\n\tlocal t = {}\n"
                "\tif params == nil or type(params.spr) ~= 'table' then return t end\n"
                "\tlocal spr = params.spr")
    t=t.replace("function main.f_animSprLookups(params)\n\tlocal t = {}\n\tfor _, a in ipairs(f_animList(params.anim)) do",
                "function main.f_animSprLookups(params)\n\tlocal t = {}\n"
                "\tif params == nil then return t end\n"
                "\tfor _, a in ipairs(f_animList(params.anim)) do")
    p.write_text(t)
# CI assert: every Lua guard from runs #6-20 present in shipped scripts
_main=(out/"external/script/main.lua").read_text(errors="ignore")
_start=(out/"external/script/start.lua").read_text(errors="ignore")
_both=_main+_start+(out/"external/script/options.lua").read_text(errors="ignore")
for marker in ["if startPreloads then startPreloads() end",                      # #6
               "if type(anims) == 'number' then anims = {anims} end",          # #7
               "if params == nil or type(params.spr) ~= 'table' then return t end",  # #7/#12
               "if params == nil then return t end",                            # #12
               "if animSetTrans and params.alpha then",                         # #8
               "motifIsInherited and motifIsInherited(offsetKey)",              # #9
               "a = animPrepare(a, ref)",                                       # #13
               "resolveCharDef and resolveCharDef(def) or def",                 # #19
               "resolveStageDef and resolveStageDef(def) or def",               # #19
               "motif.select_info.cancel.key",                                  # #18
               "motif.select_info.cell.left.key",                               # #20
               "motif.select_info.cell.right.key",
               "motif.select_info.cell.up.key",
               "motif.select_info.cell.down.key",
               "menu.random.key",  # palmenu random (menu=palmenu), NOT teammenu.random
               "fixed6 Enter confirms",
               "fixed6 confirm not gated on preload",
               "modifyGameOption('Options.Difficulty', 4)"]:
    assert marker in _both, f"Lua guard missing: {marker}"
# teammenu.cancel/random do not exist in pinned motif schema
for bad in ["teammenu.cancel.key","teammenu.random.key","select_info.stage.previous.key",
            "select_info.stage.next.key","select_info.stage.skip"]:
    assert bad not in _both, f"unguarded motif key path remains: {bad}"
assert not re.search(r"(?m)^\s*a = animPrepare\(a\)$",_both), "animPrepare(a) unguarded remains"
_sys=(out/"data/system.def").read_text(errors="ignore")
_nkeys=len(re.findall(r"(?m)^\s*[\w.]+\.key\s*=",_sys))
assert _nkeys>=80, f"motif *.key merge incomplete: {_nkeys} keys in system.def"
for _req in ["p1.name.num = 3","p2.name.num = 3","rows = 4","fight.bars.display = 1",
             "p1.teammenu.done.key = a, b, c, x, y, z, s"]:
    assert _req in _sys, f"fixed6 system.def missing {_req}"
assert not re.search(r"(?mi)^\s*p[12]\.palmenu\.done\.key\s*=.*\bs\b",_sys), "palmenu.done contains s (random conflict)"
_sel=(out/"data/select.def").read_text(errors="ignore")
assert len(re.findall(r"(?mi)^\s*randomselect\s*$",_sel))==1, "randomselect slot count != 1"
for _req in ["cell.random.spr = 151,0","pos = 10,166","title.offset = 160,16"]:
    assert _req in _sys, f"fixed7 system.def missing {_req}"
print(f"Lua guards OK, motif keys merged: {_nkeys}")
total=sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
nfiles=sum(1 for p in out.rglob("*") if p.is_file())
print(f"overlay {total/1e6:.0f} MB, {nfiles} files")
_top={d.name for d in out.iterdir()}
assert _top<={"chars","data","stages","sound","font","external","save"}, f"unexpected overlay top-level {_top}"
assert not (out/"work-dl").exists() and not (out/"content").exists(), "nested work-dl/content duplicate in overlay"
assert 1000<=nfiles<=1800, f"overlay file count insane {nfiles} (expected ~1294)"
assert total<=1_100_000_000, f"overlay too large {total} (expected ~1022MB)"
# Hard fail instead of silently shipping fiiight demo content (32MB, boot panic main.go:159)
for req in ["data/system.def","data/select.def","save/config.ini","external/script/main.lua","external/script/start.lua"]:
    assert (out/req).exists(), f"missing overlay {req}"
assert len([p for p in (out/"chars").iterdir() if p.is_dir()])>=42, "chars overlay incomplete"
assert total>900_000_000, f"overlay too small {total} - demo content would ship"
