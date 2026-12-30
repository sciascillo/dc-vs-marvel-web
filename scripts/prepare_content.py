#!/usr/bin/env python3
"""Prepare lightened DC vs Marvel content overlay for Ikemen GO WASM (fiiight).
Downloads original archive, verifies SHA-256, extracts, applies compatibility
+ lightening patches learned runs #1-24, writes overlay into fiiight/content/.
Usage: prepare_content.py <fiiight_dir>
"""
import hashlib, os, re, shutil, subprocess, sys, urllib.request, pathlib
URL="https://www.mediafire.com/file/tmpni9uv3k77cbl/DC_vs._Marvel__IKENB.rar/file"
SIZE=735959583; SHA="b65fa0c79e5396d1d88e7b6ae3b809fd81ec3a2bbf35360a212a890e0b39e606"
fiiight=pathlib.Path(sys.argv[1]).resolve(); work=pathlib.Path("work-dl"); work.mkdir(exist_ok=True)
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
subprocess.run(["unrar","x","-o+","-idq",str(rar),str(work/"x")+"/"],check=True)
roots=[p for p in (work/"x").iterdir() if p.is_dir()]; assert len(roots)==1,roots
game=roots[0]; out=fiiight/"content"
if out.exists(): shutil.rmtree(out)
out.mkdir(parents=True)
# Lighten: only runtime dirs; drop exe/lib/video/previews/backups/demo motif/intro
for d in ["chars","data","stages","sound","font"]:
    shutil.copytree(game/d,out/d)
for junk in ["data/VSelect_backups","data/_select_backup_original","data/ikemen1","data/Intro"]:
    shutil.rmtree(out/junk,ignore_errors=True)
for p in out.rglob("*"):
    if p.is_file() and p.suffix.lower() in {".exe",".dll",".bak",".spv",".ico"}: p.unlink()
for name in ["Credits.txt","README AND CREDITS.txt"]:
    if (game/name).exists(): shutil.copy(game/name,out/"data"/name)
# config: original motif/resolution, fast boot, responsive UI
cfg=(game/"save/config.ini").read_text(errors="ignore")
cfg=re.sub(r"(?m)^Motif\s*=.*","Motif = data/system.def",cfg)
cfg=re.sub(r"(?m)^BootLoadingMode\s*=.*","BootLoadingMode = 2",cfg)
cfg=re.sub(r"(?m)^GameWidth\s*=.*","GameWidth = 960",cfg)
cfg=re.sub(r"(?m)^GameHeight\s*=.*","GameHeight = 720",cfg)
cfg=re.sub(r"(?m)^UiRepeatDelay\s*=.*","UiRepeatDelay = 12",cfg)
(out/"save").mkdir(exist_ok=True); (out/"save/config.ini").write_text(cfg)
def patch(path,fn):
    p=out/path
    if p.exists():
        t=p.read_text(errors="ignore"); p.write_text(fn(t))
# system.def: no boot storyboards (fast), team mode names, all title items, Enter confirms
def sysdef(t):
    t=re.sub(r"(?mi)^\s*(logo|intro)\.storyboard\s*=.*",r"\1.storyboard =",t)
    t=re.sub(r"(?mi)^\s*teammenu\.itemname\.single\s*=.*","teammenu.itemname.single = Single",t)
    t=re.sub(r"(?mi)^\s*teammenu\.itemname\.simul\s*=.*","teammenu.itemname.simul = Simul",t)
    t=re.sub(r"(?mi)^\s*teammenu\.itemname\.turns\s*=.*","teammenu.itemname.turns = Turns",t)
    t=re.sub(r"(?mi)^\s*teammenu\.itemname\.tag\s*=.*","teammenu.itemname.tag = Tag",t)
    # add Enter (return) to *.done.key lines lacking it
    t=re.sub(r"(?mi)^(\s*[\w.]*\.done\.key\s*=\s*)(.*)$",
             lambda m:m.group(1)+m.group(2)+( "" if "return" in m.group(2) else ", return"),t)
    return t
patch("data/system.def",sysdef)
# select.def: drop missing stages, normalize backslashes
def sel(t):
    t=t.replace("\\","/")
    return "\n".join(l for l in t.splitlines() if "Shadowland" not in l and "sinisterlair" not in l)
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
sp=out/"data/system.zss"
if sp.exists():
    lines=sp.read_text(errors="ignore").splitlines()
    sp.write_text("\n".join(l for l in lines if "inRunState" not in l and "runState" not in l))
# stage defs: bare spr= -> stages/ prefix; blank missing bgmusic; NewYorkA.D..sff rename
for p in (out/"stages").glob("*.def"):
    t=p.read_text(errors="ignore").replace("\\","/")
    t=re.sub(r"(?mi)^(\s*spr\s*=\s*)([^/\s][^\s]*\.sff)",r"\1stages/\2",t)
    t=t.replace("NewYorkA.D..sff","NewYorkAD.sff")
    def bg(m):
        f=m.group(2).strip()
        return m.group(0) if (out/f).exists() or (out/"sound"/pathlib.Path(f).name).exists() else m.group(1)
    t=re.sub(r"(?mi)^(\s*bgmusic\s*=\s*)(\S+)",bg,t)
    p.write_text(t)
bad=out/"stages/NewYorkA.D..sff"
if bad.exists(): bad.rename(out/"stages/NewYorkAD.sff")
total=sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
print(f"overlay {total/1e6:.0f} MB, {sum(1 for p in out.rglob('*') if p.is_file())} files")
