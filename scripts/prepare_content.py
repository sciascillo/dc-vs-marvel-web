#!/usr/bin/env python3
"""Prepare DC vs Marvel IkemenB content for the Ikemen GO WASM shell.

Downloads the original fan-game archive from its MediaFire page (the game
content is NOT stored in this repository), verifies its SHA-256, extracts it
with unrar, cleans desktop-only files and overlays the game directories into
the fiiight checkout's content/ folder.

Usage: prepare_content.py <fiiight-checkout-dir>
"""
import hashlib
import http.cookiejar
import os
import re
import shutil
import subprocess
import sys
import urllib.request

PAGE = "https://www.mediafire.com/file/tmpni9uv3k77cbl/DC_vs._Marvel__IKENB.rar/file"
SHA256 = "b65fa0c79e5396d1d88e7b6ae3b809fd81ec3a2bbf35360a212a890e0b39e606"
EXPECTED_BYTES = 735959583
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
OVERLAY_DIRS = ["chars", "data", "stages", "sound", "font", "external", "video"]
# Stage entries referenced by select.def but absent from the original archive.
MISSING_STAGES = ["shadowland.def", "sinisterlair.def"]


def download(dest):
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    def fetch(url, headers=None):
        req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
        return opener.open(req, timeout=120)

    with fetch(PAGE) as r:
        html = r.read().decode("utf-8", "replace")
    m = re.search(r'href="(https://download\d*\.mediafire\.com/[^"]+)"', html)
    if not m:
        raise SystemExit("Direct MediaFire download link not found")
    link = m.group(1).replace("&amp;", "&")
    print(f"Downloading archive from {link.split('/')[2]} ...", flush=True)
    h = hashlib.sha256()
    total = 0
    with fetch(link, {"Referer": PAGE}) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            total += len(chunk)
    print(f"Downloaded {total} bytes, sha256={h.hexdigest()}")
    if total != EXPECTED_BYTES or h.hexdigest() != SHA256:
        raise SystemExit("Archive size/SHA-256 mismatch, refusing to continue")


def neutralize_missing_refs(game):
    """Blank or repair remaining references to files absent from the archive.

    Desktop Ikemen/Windows tolerates missing storyboard/BGM files, wrong-case
    filenames and backslash paths; the WASM preload (case-sensitive virtual
    filesystem) panics on them with "Failed to start / Engine exited with
    code 1" before the title screen. Only references that cannot resolve to
    a shipped file are touched.
    """
    # select.def stage paths use Windows backslashes (stages\Foo.def).
    select_def = os.path.join(game, "data", "select.def")
    with open(select_def, encoding="utf-8", errors="replace") as f:
        text = f.read()
    fixed = text.replace("stages\\", "stages/")
    if fixed != text:
        print("Normalized backslash stage paths in select.def")
        with open(select_def, "w", encoding="utf-8") as f:
            f.write(fixed)

    # Character .def files: blank intro/ending storyboards whose file is not
    # in the character folder (19 of 42 chars point at missing ending.def /
    # intro.def), and fix wrong-case file references (e.g. She-Hulk st5 =
    # confing.cns vs shipped Confing.cns).
    chars_dir = os.path.join(game, "chars")
    story_blanked = case_fixed = 0
    for name in os.listdir(chars_dir):
        char_dir = os.path.join(chars_dir, name)
        if not os.path.isdir(char_dir):
            continue
        files = {f.lower(): f for f in os.listdir(char_dir)}
        for fn in os.listdir(char_dir):
            if not fn.lower().endswith(".def"):
                continue
            path = os.path.join(char_dir, fn)
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines(keepends=True)
            out = []
            for line in lines:
                code, sep, comment = line.partition(";")
                m = re.match(r"(\s*(?:intro|ending)\.storyboard\s*=\s*)(\S+)", code, re.I)
                if m and not os.path.exists(os.path.join(char_dir, m.group(2))):
                    story_blanked += 1
                    line = m.group(1) + ("\n" if line.endswith("\n") else "")
                    out.append(line)
                    continue
                m = re.match(r"(\s*[\w.]+\s*=\s*)([^\s;/\\]+\."
                             r"(?:def|sff|snd|air|cns|cmd|cma|act|st|dat|mp3|ogg))\s*$",
                             code.strip(), re.I)
                if m:
                    value = m.group(2)
                    # Filenames with spaces (e.g. "She-Hulk VSD.sff") do not
                    # match the regex above and are left untouched.
                    if (not os.path.exists(os.path.join(char_dir, value))
                            and value.lower() in files):
                        case_fixed += 1
                        indent = line[:len(line) - len(line.lstrip())]
                        key = code.split("=", 1)[0].strip()
                        line = f"{indent}{key} = {files[value.lower()]}"
                        if sep:
                            line += f" ;{comment.rstrip()}"
                        line += "\n"
                out.append(line)
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(out)
    print(f"Blanked {story_blanked} missing character storyboards, "
          f"fixed {case_fixed} wrong-case character file references")

    # Stage attachedChar with wrong case (interactivestageChar.def vs
    # shipped interactivestagechar.def).
    stages_dir = os.path.join(game, "stages")
    attached_fixed = 0
    for fn in os.listdir(stages_dir):
        if not fn.lower().endswith(".def"):
            continue
        path = os.path.join(stages_dir, fn)
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        def fix_attached(m):
            nonlocal attached_fixed
            value = m.group(2).replace("\\", "/")
            if os.path.exists(os.path.join(stages_dir, value)):
                return m.group(0)
            sub, _, base = value.rpartition("/")
            sub_dir = os.path.join(stages_dir, sub) if sub else stages_dir
            if os.path.isdir(sub_dir):
                for cand in os.listdir(sub_dir):
                    if cand.lower() == base.lower():
                        attached_fixed += 1
                        return m.group(1) + (f"{sub}/{cand}" if sub else cand)
            return m.group(0)
        text = re.sub(r"(?im)^(\s*attachedChar\s*=\s*)([^\s;]+)", fix_attached, text)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    print(f"Fixed {attached_fixed} stage attachedChar references")

    # Alternate motif data/ikemen1 (shipped but unused): its BGM files
    # (sound/Title.mp3 etc.) and gameover storyboard are absent, and its
    # logo/credits videos live under video/, not next to the .def.
    ikemen1 = os.path.join(game, "data", "ikemen1")
    motif_fixed = 0
    if os.path.isdir(ikemen1):
        for fn in os.listdir(ikemen1):
            if not fn.lower().endswith(".def"):
                continue
            path = os.path.join(ikemen1, fn)
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines(keepends=True)
            out = []
            for line in lines:
                code = line.split(";", 1)[0]
                m = re.match(r"(\s*([\w.]+)\s*=\s*)(\S+)", code)
                if m:
                    key, value = m.group(2).lower(), m.group(3).replace("\\", "/")
                    exists = (os.path.exists(os.path.join(game, value))
                              or os.path.exists(os.path.join(ikemen1, value))
                              or os.path.exists(os.path.join(game, "data", value))
                              or os.path.exists(os.path.join(game, "font", value)))
                    if not exists and (key == "bgm" or key.endswith(".bgm")
                                       or key.endswith("storyboard")):
                        motif_fixed += 1
                        line = m.group(1) + ("\n" if line.endswith("\n") else "")
                    elif (key == "path" and not exists
                          and os.path.exists(os.path.join(game, "video", value))):
                        motif_fixed += 1
                        line = m.group(1) + f"video/{value}" + \
                            ("\n" if line.endswith("\n") else "")
                out.append(line)
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(out)
    print(f"Neutralized {motif_fixed} missing ikemen1 motif references")

    # Font .def files: wrong-case sprite (pixel.sff vs Pixel.sff) and
    # Windows system fonts that are not shipped (arial.ttf, msgothic.ttc)
    # point at the shipped Open Sans instead.
    font_fixed = 0
    for font_dir in (os.path.join(game, "font"),
                     os.path.join(game, "data", "ikemen1", "fonts")):
        if not os.path.isdir(font_dir):
            continue
        files = {f.lower(): f for f in os.listdir(font_dir)}
        for fn in os.listdir(font_dir):
            if not fn.lower().endswith(".def"):
                continue
            path = os.path.join(font_dir, fn)
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
            def fix_font(m):
                nonlocal font_fixed
                value = m.group(2)
                if os.path.exists(os.path.join(font_dir, value)):
                    return m.group(0)
                if value.lower() in files:
                    font_fixed += 1
                    return m.group(1) + files[value.lower()]
                fallback = os.path.join(game, "font", "Open_Sans",
                                        "OpenSans-Regular.ttf")
                if value.lower().endswith((".ttf", ".ttc")) and os.path.exists(fallback):
                    font_fixed += 1
                    return m.group(1) + "Open_Sans/OpenSans-Regular.ttf"
                return m.group(0)
            text = re.sub(r"(?im)^(\s*File\s*=\s*)([^\s;]+)", fix_font, text)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    print(f"Fixed {font_fixed} font file references")


def main():
    fiiight = os.path.abspath(sys.argv[1])
    work = os.path.abspath("work-ci")
    os.makedirs(work, exist_ok=True)
    archive = os.path.join(work, "game.rar")
    if not (os.path.exists(archive) and os.path.getsize(archive) == EXPECTED_BYTES):
        download(archive)

    extract_dir = os.path.join(work, "extracted")
    if os.path.isdir(extract_dir):
        shutil.rmtree(extract_dir)
    os.makedirs(extract_dir)
    subprocess.run(["unrar", "x", "-o+", "-idq", archive, extract_dir + "/"], check=True)

    roots = [os.path.join(extract_dir, d) for d in os.listdir(extract_dir)
             if os.path.isdir(os.path.join(extract_dir, d))]
    if len(roots) != 1:
        raise SystemExit(f"Expected one game root folder, found {roots}")
    game = roots[0]
    print(f"Game root: {game}")

    # Drop select.def stage entries whose files are not in the archive.
    select_def = os.path.join(game, "data", "select.def")
    with open(select_def, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    kept = [ln for ln in lines
            if not any(s in ln.lower().replace("\\", "/") for s in MISSING_STAGES)]
    if len(kept) != len(lines):
        print(f"Removed {len(lines) - len(kept)} missing-stage lines from select.def")
        with open(select_def, "w", encoding="utf-8") as f:
            f.writelines(kept)

    # The WASM preload resolves stage sprite paths from the game root, unlike
    # desktop Ikemen which also accepts bare filenames next to the stage .def.
    # Normalize "spr = Foo.sff" to "spr = stages/Foo.sff" (and backslashes).
    stages_dir = os.path.join(game, "stages")
    fixed = 0
    for fn in os.listdir(stages_dir):
        if not fn.lower().endswith(".def"):
            continue
        path = os.path.join(stages_dir, fn)
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        def fix_spr(m):
            nonlocal fixed
            value = m.group(2).strip().replace("\\", "/")
            if "/" not in value and os.path.exists(os.path.join(stages_dir, value)):
                fixed += 1
                return f"{m.group(1)}stages/{value}"
            return m.group(0)
        text = re.sub(r"(?im)^(\s*spr\s*=\s*)([^\s;]+)", fix_spr, text)
        text = re.sub(r"(?im)^(\s*bgmusic\s*=\s*sound)\\", r"\1/", text)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    print(f"Normalized {fixed} stage sprite paths")

    # mugen.cfg points StartStage at a stage that is not in the archive.
    cfg = os.path.join(game, "data", "mugen.cfg")
    with open(cfg, encoding="utf-8", errors="replace") as f:
        cfg_text = f.read()
    cfg_text = cfg_text.replace("stages/metropolis.def", "stages/Metropolisroof.def")
    with open(cfg, "w", encoding="utf-8") as f:
        f.write(cfg_text)

    # The WASM preload panics on references to files that are not in the
    # archive, where desktop Ikemen tolerates them. Neutralize them:
    # - stage bgmusic pointing at missing files -> blank
    # - mugen.cfg music plugins backed by Windows .dll files -> comment out
    # - character palette references with wrong name/case -> real filename
    blanked = 0
    for fn in os.listdir(stages_dir):
        if not fn.lower().endswith(".def"):
            continue
        path = os.path.join(stages_dir, fn)
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines(keepends=True)
        out = []
        for line in lines:
            m = re.match(r"(\s*bgmusic\s*=\s*)([^\s;]+)", line, re.I)
            if m:
                value = m.group(2).replace("\\", "/")
                if not os.path.exists(os.path.join(game, value)):
                    blanked += 1
                    line = m.group(1) + "\n"
            out.append(line)
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(out)
    print(f"Blanked {blanked} missing stage bgmusic references")

    with open(cfg, encoding="utf-8", errors="replace") as f:
        cfg_lines = f.read().splitlines(keepends=True)
    cfg_lines = [
        (";" + line) if re.match(r"\s*plugin\s*=.*\.dll", line, re.I) else line
        for line in cfg_lines
    ]
    with open(cfg, "w", encoding="utf-8") as f:
        f.writelines(cfg_lines)

    chars_dir = os.path.join(game, "chars")
    pal_fixed = 0
    for name in os.listdir(chars_dir):
        char_dir = os.path.join(chars_dir, name)
        if not os.path.isdir(char_dir):
            continue
        files = {f.lower(): f for f in os.listdir(char_dir)}
        for fn in os.listdir(char_dir):
            if not fn.lower().endswith(".def"):
                continue
            path = os.path.join(char_dir, fn)
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
            def fix_pal(m):
                nonlocal pal_fixed
                value = m.group(2)
                if os.path.exists(os.path.join(char_dir, value)):
                    return m.group(0)
                for cand in (value.lower(), "pal" + value.lower()):
                    if cand in files:
                        pal_fixed += 1
                        return m.group(1) + files[cand]
                return m.group(0)
            text = re.sub(r"(?im)^(\s*pal\d+\s*=\s*)([^\s;]+)", fix_pal, text)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    print(f"Fixed {pal_fixed} character palette references")

    neutralize_missing_refs(game)

    # "NewYorkA.D..sff" contains "..", which the browser zip filesystem
    # treats as a parent-directory reference, so the file is never found.
    # Rename it and update the stage reference.
    stages_dir = os.path.join(game, "stages")
    old_sff = os.path.join(stages_dir, "NewYorkA.D..sff")
    if os.path.exists(old_sff):
        os.rename(old_sff, os.path.join(stages_dir, "NewYorkAD.sff"))
        stage_def = os.path.join(stages_dir, "NewYorkA.D._1.1NoZoom.def")
        with open(stage_def, encoding="utf-8", errors="replace") as f:
            text = f.read()
        text = text.replace("NewYorkA.D..sff", "NewYorkAD.sff")
        with open(stage_def, "w", encoding="utf-8") as f:
            f.write(text)
        print("Renamed NewYorkA.D..sff -> NewYorkAD.sff")

    # The game scripts are newer than the pinned WASM engine: main.lua
    # calls startPreloads(), a binding this engine build does not expose,
    # crashing boot with "attempt to call a non-function object" at
    # main.lua:963. Guard the call; queueCharPreload/queueStagePreload do
    # exist, so f_startPreloads() still queues/materializes as before.
    main_lua = os.path.join(game, "external", "script", "main.lua")
    with open(main_lua, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if "\tstartPreloads()\n" in text:
        text = text.replace(
            "\tstartPreloads()\n",
            "\tif type(startPreloads) == 'function' then startPreloads() end\n",
            1)
        with open(main_lua, "w", encoding="utf-8") as f:
            f.write(text)
        print("Guarded startPreloads() call in external/script/main.lua")

    # Same version skew: the newer scripts expect motif portrait anim
    # values as a list, but the pinned engine exposes a single number
    # (-1 for none), so f_animList() crashes with "bad argument #1 to
    # ipairs (table expected, got number)" at main.lua:763 during boot
    # preload. Normalize a numeric anim to a one-entry list (or empty
    # when negative), and guard f_sprList() against a non-table spr.
    with open(main_lua, encoding="utf-8", errors="replace") as f:
        text = f.read()
    anim_old = ("local function f_animList(anims)\n"
                "\tlocal t = {}\n"
                "\tfor _, a in ipairs(anims) do\n")
    anim_new = ("local function f_animList(anims)\n"
                "\tlocal t = {}\n"
                "\tif type(anims) == 'number' then\n"
                "\t\tif anims >= 0 then table.insert(t, anims) end\n"
                "\t\treturn t\n"
                "\tend\n"
                "\tif type(anims) ~= 'table' then return t end\n"
                "\tfor _, a in ipairs(anims) do\n")
    spr_old = "\tlocal spr = params.spr\n\tfor i = 1, #spr - 1, 2 do\n"
    spr_new = ("\tlocal spr = params.spr\n"
               "\tif type(spr) ~= 'table' then return t end\n"
               "\tfor i = 1, #spr - 1, 2 do\n")
    if anim_old in text or spr_old in text:
        text = text.replace(anim_old, anim_new, 1)
        text = text.replace(spr_old, spr_new, 1)
        with open(main_lua, "w", encoding="utf-8") as f:
            f.write(text)
        print("Normalized numeric portrait anim in external/script/main.lua")

    # Same version skew: the newer scripts call animSetTrans() with
    # params.trans / params.alpha, but the pinned engine exposes neither
    # the binding nor those motif fields, so portrait materialization
    # crashes with "attempt to index a non-table object(nil) with key
    # '1'" at main.lua:832. Guard every animSetTrans() call in main.lua
    # and start.lua (char portrait, stage portrait, select portrait).
    trans_old = "animSetTrans(a, params.trans, params.alpha[1], params.alpha[2])"
    trans_new = ("if type(animSetTrans) == 'function' "
                 "and type(params.alpha) == 'table' then "
                 "animSetTrans(a, params.trans, params.alpha[1], "
                 "params.alpha[2]) end")
    for lua_name in ("main.lua", "start.lua"):
        lua_path = os.path.join(game, "external", "script", lua_name)
        with open(lua_path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if trans_old in text:
            text = text.replace(trans_old, trans_new)
            with open(lua_path, "w", encoding="utf-8") as f:
                f.write(text)
            print(f"Guarded animSetTrans() calls in external/script/{lua_name}")

    # Same version skew: start.lua calls motifIsInherited(), a binding
    # the pinned engine does not expose, crashing portrait drawing with
    # "attempt to call a non-function object" at start.lua:797. The
    # motif defines p1/p2 face offsets explicitly (not inherited), so
    # treat a missing binding as "not inherited" to keep the original
    # positioning (pos + offset, no per-member spacing added).
    start_lua = os.path.join(game, "external", "script", "start.lua")
    with open(start_lua, encoding="utf-8", errors="replace") as f:
        text = f.read()
    inherited_old = "if offsetKey and not motifIsInherited(offsetKey) then"
    inherited_new = ("if offsetKey and (type(motifIsInherited) ~= 'function' "
                     "or not motifIsInherited(offsetKey)) then")
    if inherited_old in text:
        text = text.replace(inherited_old, inherited_new, 1)
        with open(start_lua, "w", encoding="utf-8") as f:
            f.write(text)
        print("Guarded motifIsInherited() call in external/script/start.lua")

    # Same version skew: some motif portrait params tables the newer
    # scripts expect (e.g. vs_screen stage portrait) are nil under the
    # pinned engine, so f_animSprLookups() crashes boot preload with
    # "attempt to index a non-table object(nil) with key 'anim'" at
    # main.lua:792. Guard both lookup helpers against a non-table
    # params: no lookups means that portrait simply is not drawn.
    with open(main_lua, encoding="utf-8", errors="replace") as f:
        text = f.read()
    lookups_old = ("function main.f_animSprLookups(params)\n"
                   "\tlocal t = {}\n"
                   "\tfor _, a in ipairs(f_animList(params.anim)) do\n")
    lookups_new = ("function main.f_animSprLookups(params)\n"
                   "\tlocal t = {}\n"
                   "\tif type(params) ~= 'table' then return t end\n"
                   "\tfor _, a in ipairs(f_animList(params.anim)) do\n")
    sprlist_old = ("function main.f_sprList(params)\n"
                   "\tlocal t = {}\n"
                   "\tlocal spr = params.spr\n")
    sprlist_new = ("function main.f_sprList(params)\n"
                   "\tlocal t = {}\n"
                   "\tif type(params) ~= 'table' then return t end\n"
                   "\tlocal spr = params.spr\n")
    if lookups_old in text or sprlist_old in text:
        text = text.replace(lookups_old, lookups_new, 1)
        text = text.replace(sprlist_old, sprlist_new, 1)
        with open(main_lua, "w", encoding="utf-8") as f:
            f.write(text)
        print("Guarded nil portrait params in external/script/main.lua")

    # Same version skew: start.lua f_loadPalettes() calls animPrepare(a)
    # with one argument, but the pinned engine binding is
    # animPrepare(anim, charRef) and reads argument 2 as a number,
    # crashing character select with "start.lua:3576: Argument 2 is not
    # a number: nil". The character ref is already in scope as `ref`
    # (the pinned engine's own start.lua passes it the same way).
    with open(start_lua, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if "\ta = animPrepare(a)\n" in text:
        text = text.replace("\ta = animPrepare(a)\n",
                            "\ta = animPrepare(a, ref)\n", 1)
        with open(start_lua, "w", encoding="utf-8") as f:
            f.write(text)
        print("Passed char ref to animPrepare() in external/script/start.lua")

    # Same version skew: data/system.zss has a "Reversal frame handling"
    # block using the inRunState trigger and runState sctrl, neither of
    # which the pinned engine's ZSS compiler knows, so compiling
    # system.zss at boot fails with "data/system.zss:30: Invalid data:
    # inrunstate" (main.lua:3765). The pinned engine's own system.zss
    # has no reversal block; drop the whole block (it only re-runs
    # state -1 on the first controllable frame after a hit state).
    system_zss = os.path.join(game, "data", "system.zss")
    with open(system_zss, encoding="utf-8", errors="replace") as f:
        text = f.read()
    reversal_old = (
        "# Reversal frame handling\n"
        "# If a player just got out of a hit state and regained control, execute their state -1 code again\n"
        "# This allows them to counter attack on the first possible frame\n"
        "if !isHelper && pauseTime = 0 {\n"
        "\tif !inCustomState {\n"
        "\t\tif !inRunState && time = 0 && ctrl && moveType = I && !map(_iksys_reversal_prevctrl) && map(_iksys_reversal_gothit) {\n"
        "\t\t\trunState{value: -1}\n"
        "\t\t}\n"
        "\t}\n"
        "\t# Update flags to compare them in the next frame\n"
        "\tmap(_iksys_reversal_gothit) := moveType = H || stateNo = const(StateDownedGetHit_gettingUp);\n"
        "\tmap(_iksys_reversal_prevctrl) := ctrl;\n"
        "}\n"
        "\n")
    if reversal_old in text:
        text = text.replace(reversal_old, "", 1)
        with open(system_zss, "w", encoding="utf-8") as f:
            f.write(text)
        print("Removed reversal block from data/system.zss")

    # Same version skew: the newer data/*.zss call the version triggers
    # with a component argument -- mugenVersion(major) / ikemenVersion
    # (major|minor) -- but the pinned engine exposes both as bare float
    # triggers (mugenVersion < 1.0 in its own training.zss/common1),
    # so compiling training.zss at boot fails with "data/training.zss:
    # 108: No comparison operator / Token = '(' / String = 'major) = 0'"
    # (main.lua:3765). Rewrite every component check in data/*.zss to
    # the pinned float form: major = 0 -> < 1.0, major = 1 -> >= 1.0
    # (the engine maps mugenver 1.0/1.1 to 1.0/1.1, anything else below
    # 1.0), and activetag.zss's WinMugen test (ikemen major/minor both
    # 0 and mugen major != 1) to ikemenVersion < 0.1 (absent or 0.0.x)
    # and mugenVersion < 1.0.
    version_fixed = 0
    data_dir = os.path.join(game, "data")
    for fn in os.listdir(data_dir):
        if not fn.lower().endswith(".zss"):
            continue
        path = os.path.join(data_dir, fn)
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        fixed = text.replace(
            "ikemenVersion(major) = 0 && ikemenVersion(minor) = 0 "
            "&& mugenVersion(major) != 1",
            "ikemenVersion < 0.1 && mugenVersion < 1.0")
        fixed = fixed.replace("mugenVersion(major) = 0",
                              "mugenVersion < 1.0")
        fixed = fixed.replace("mugenVersion(major) = 1",
                              "mugenVersion >= 1.0")
        if fixed != text:
            version_fixed += 1
            with open(path, "w", encoding="utf-8") as f:
                f.write(fixed)
    print(f"Rewrote version-trigger checks in {version_fixed} data/*.zss files")

    # Same version skew: the newer engine fills missing motif input
    # bindings (*.key) from data/system.base.def defaults, but the
    # pinned engine does not, so team select crashes with
    # "start.lua:3395: attempt to index a non-table object(nil) with
    # key 'key'" (motif.select_info.p1.teammenu.cancel is nil: the
    # screenpack's system.def defines no *.key lines at all). Copy
    # every *.key default from system.base.def into system.def,
    # section by section, skipping keys already defined. Only input
    # bindings are merged, so no visual defaults change.
    base_def = os.path.join(game, "data", "system.base.def")
    system_def = os.path.join(game, "data", "system.def")
    if os.path.exists(base_def) and os.path.exists(system_def):
        import re as _re
        key_re = _re.compile(r"^\s*([\w.]*\.key)\s*=")
        sec_re = _re.compile(r"^\s*\[([^\]]+)\]")
        defaults = {}
        section = None
        with open(base_def, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = sec_re.match(line)
                if m:
                    section = m.group(1).strip().lower()
                    continue
                m = key_re.match(line)
                if m and section:
                    text = line.strip()
                    # Enter (= start button "s") must confirm in every
                    # menu, as Francesco expects; base defaults only
                    # list a/b/c/x/y/z and reserve s for hiscore.
                    if m.group(1).lower().endswith("done.key"):
                        text = text + ", s"
                    elif m.group(1).lower().endswith("hiscore.key"):
                        text = text.replace("= s", "= d")
                    defaults.setdefault(section, []).append(
                        (m.group(1).lower(), text))
        with open(system_def, encoding="utf-8", errors="replace") as f:
            sys_lines = f.read().splitlines()
        existing = set()
        section = None
        for line in sys_lines:
            m = sec_re.match(line)
            if m:
                section = m.group(1).strip().lower()
                continue
            m = key_re.match(line)
            if m and section:
                existing.add((section, m.group(1).lower()))
        missing = {sec: [text for key, text in items
                         if (sec, key) not in existing]
                   for sec, items in defaults.items()}
        missing = {sec: items for sec, items in missing.items() if items}
        out = []
        section = None
        inserted = 0
        for line in sys_lines:
            m = sec_re.match(line)
            if m:
                if section in missing:
                    out.extend(missing.pop(section))
                    inserted += 1
                section = m.group(1).strip().lower()
            out.append(line)
        if section in missing:
            out.extend(missing.pop(section))
            inserted += 1
        for sec, items in missing.items():
            out.append(f"[{sec.title()}]")
            out.extend(items)
            inserted += 1
        # Title menu sits too low (pos y=158, spacing 16, 5 visible
        # items -> OPTIONS/QUIT cut live 2026-12-30, still cut at
        # y=138/spacing 14 because only 5 of 7 items are in the
        # window). Show all 7 items, lifted and tightened inside
        # the 240p frame: 124 + 6*13 = 202.
        out = [re.sub(r"^(\s*menu\.pos\s*=\s*159\s*,\s*)\d+\s*$",
                      r"\g<1>124", ln) for ln in out]
        out = [re.sub(r"^(\s*menu\.item\.spacing\s*=\s*0\s*,\s*)\d+\s*$",
                      r"\g<1>13", ln) for ln in out]
        out = [re.sub(r"^(\s*menu\.window\.visibleitems\s*=\s*)\d+\s*$",
                      r"\g<1>7", ln) for ln in out]
        # Team menu offered only TAG live 2026-12-30: the screenpack
        # blanks teammenu.itemname.single/simul/turns, and the pinned
        # engine builds the item list from named entries only, so
        # SINGLE was unreachable. Name every mode (base defaults).
        for mode, label in (("single", "Single"), ("simul", "Simul"),
                            ("turns", "Turns"), ("tag", "Tag")):
            out = [re.sub(r"^(\s*teammenu\.itemname\." + mode +
                          r"\s*=).*$", r"\g<1> " + label, ln)
                   for ln in out]
        # Skip logo/intro storyboards at boot: they fetch ~23MB
        # (data/Intro + intro.sff) and play a long intro before the
        # title menu in the browser (live 2026-12-30). Blank them so
        # boot goes straight to PRESS START / title.
        out = [re.sub(r"^(\s*(?:logo|intro)\.storyboard\s*=).*$",
                      r"\g<1>", ln) for ln in out]
        with open(system_def, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        total = sum(len(v) for v in defaults.values())
        print(f"Merged default *.key bindings from system.base.def "
              f"into system.def ({total} defaults, {inserted} sections)")

    # Same version skew, one level deeper: merging the *.key defaults
    # into system.def (above) is not enough for the team menu cancel
    # binding. The newer start.lua reads
    # motif.select_info['p' .. side].teammenu.cancel.key, but the
    # pinned engine's motif schema has no teammenu.cancel entry at
    # all (its own start.lua exits the team menu with
    # motif.select_info.cancel.key), so the merged
    # p1/p2.teammenu.cancel.key lines are ignored and confirming
    # TEAM ARCADE still crashes with "start.lua:3395: attempt to
    # index a non-table object(nil) with key 'key'". Point the newer
    # script at the binding the pinned engine actually provides
    # (select_info.cancel.key, default "m"), keeping the newer
    # cancelPreviousSide() behaviour around it.
    with open(start_lua, encoding="utf-8", errors="replace") as f:
        text = f.read()
    team_cancel_old = ("getInput(t_cmd, motif.select_info['p' .. side]"
                       ".teammenu.cancel.key)")
    team_cancel_new = "getInput(t_cmd, motif.select_info.cancel.key)"
    if team_cancel_old in text:
        text = text.replace(team_cancel_old, team_cancel_new, 1)
        with open(start_lua, "w", encoding="utf-8") as f:
            f.write(text)
        print("Pointed team menu cancel at select_info.cancel.key "
              "in external/script/start.lua")

    # Same version skew, same shape: the newer start.lua stage menu
    # (f_stageMenu, reached when PRACTICE lets the player pick a
    # stage) reads motif.select_info.stage.previous/next/skip.*.key,
    # but the pinned engine's motif schema has no stage.previous /
    # stage.next / stage.skip entries at all (its own start.lua
    # navigates the stage list with cell.left/right/up/down.key), so
    # the merged stage.*.key lines are ignored and starting a
    # training match crashes with "start.lua:4225: attempt to index
    # a non-table object(nil) with key 'key'" (seen live 2026-12-30,
    # after the resolveCharDef guard let PRACTICE reach stage
    # select). Point the newer script at the bindings the pinned
    # engine actually provides; the defaults are the same keys
    # (previous L = left, next R = right, skip.previous U = up,
    # skip.next D = down).
    with open(start_lua, encoding="utf-8", errors="replace") as f:
        text = f.read()
    stage_key_map = [
        ("motif.select_info.stage.previous.key",
         "motif.select_info.cell.left.key"),
        ("motif.select_info.stage.next.key",
         "motif.select_info.cell.right.key"),
        ("motif.select_info.stage.skip.previous.key",
         "motif.select_info.cell.up.key"),
        ("motif.select_info.stage.skip.next.key",
         "motif.select_info.cell.down.key"),
    ]
    stage_keys_fixed = 0
    for old_key, new_key in stage_key_map:
        if old_key in text:
            text = text.replace(old_key, new_key)
            stage_keys_fixed += 1
    if stage_keys_fixed:
        with open(start_lua, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Pointed {stage_keys_fixed} stage menu keys at "
              "cell.left/right/up/down.key in external/script/start.lua")

    # Same version skew: main.lua f_findCharRef()/f_findStageRef()
    # call resolveCharDef()/resolveStageDef(), bindings the pinned
    # engine does not expose, crashing PRACTICE with "main.lua:634:
    # attempt to call a non-function object" (seen live 2026-12-30).
    # Guard both lookups (and the command-line stage check at line
    # 1151): without resolution, refs are matched by declaration
    # name only, which is how the pinned engine's own scripts work.
    with open(main_lua, encoding="utf-8", errors="replace") as f:
        text = f.read()
    text = text.replace(
        "local path = resolveCharDef(def)",
        "local path = type(resolveCharDef) == 'function' "
        "and resolveCharDef(def) or nil")
    text = text.replace(
        "local path = resolveStageDef(def)",
        "local path = type(resolveStageDef) == 'function' "
        "and resolveStageDef(def) or nil")
    text = text.replace(
        "if resolveStageDef(flags['-s']) ~= nil then",
        "if type(resolveStageDef) == 'function' "
        "and resolveStageDef(flags['-s']) ~= nil then")
    with open(main_lua, "w", encoding="utf-8") as f:
        f.write(text)
    print("Guarded resolveCharDef/resolveStageDef calls "
          "in external/script/main.lua")

    # Visual root cause (Francesco, 2026-12-30: sprites/HUD/select all
    # wrong): save/config.ini was never shipped, so the pinned engine
    # fell back to its embedded defaults -- Motif=data/ikemen1/system.def
    # (HD 1280x720 screenpack) and GameWidth/Height 1280x720 -- instead
    # of the game's own config (Motif=data/system.def, 960x720, 4:3).
    # That is why the menu showed the Ikemen GO HD motif, the select
    # grid was an 8-column trapezoid with empty rows, lifebars were
    # tiny in a corner and sprites/camera were stretched. The shipped
    # save/config.ini below fixes the motif/resolution; here we fix
    # the page shell to a smaller 4:3 stage (max 960x720, centred,
    # like early Akiba Brawlers) and migrate browsers that already
    # persisted the wrong HD config in localStorage (the fs-shim
    # restores /save/ from localStorage over the shipped file).
    index_html = os.path.join(fiiight, "web", "index.html")
    if os.path.exists(index_html):
        with open(index_html, encoding="utf-8", errors="replace") as f:
            html = f.read()
        # Reserve a 28px strip at the bottom for the page's #credit
        # footer: with the canvas filling the viewport height, the
        # fixed footer overlapped the canvas's bottom ~15px and hid
        # the lower half of the menu's last item (OPTIONS, seen live
        # 2026-12-30 on run #21) plus the select grid's bottom row.
        html = html.replace(
            "width: min(100vw, calc(100vh * 16 / 9));",
            "width: min(960px, 100vw, calc((100vh - 28px) * 4 / 3));")
        # NOTE: margin-bottom on the canvas made the flex stage
        # overflow by 28px and crop ~14px top+bottom (OPTIONS/select
        # bottom/HUD cut live 2026-12-30). Reserve the footer strip
        # with stage padding instead.
        html = html.replace(
            "height: min(100vh, calc(100vw * 9 / 16));",
            "height: min(720px, calc(100vh - 28px), calc(100vw * 3 / 4));")
        html = html.replace(
            "#stage {\n\t\tposition: fixed;\n\t\tinset: 0;",
            "#stage {\n\t\tposition: fixed;\n\t\tinset: 0;\n"
            "\t\tbox-sizing: border-box;\n\t\tpadding-bottom: 28px;")
        html = html.replace(
            '<canvas id="ikemen-canvas" width="1280" height="720">',
            '<canvas id="ikemen-canvas" width="960" height="720">')
        html = html.replace("<title>Ikemen GO</title>",
                            "<title>Ultimate Fight</title>")
        migration = (
            "<script>try{for(var i=localStorage.length-1;i>=0;i--){"
            "var k=localStorage.key(i);"
            "if(k&&k.indexOf('save/config.ini')>=0){"
            "var v=atob(localStorage.getItem(k)||'');"
            "if(v.indexOf('ikemen1')>=0||/GameWidth\\s*=\\s*1280/.test(v)"
            "||!/BootLoadingMode\\s*=\\s*2/.test(v))"
            "localStorage.removeItem(k);}}}catch(e){}</script>\n")
        if "save/config.ini" not in html:
            html = html.replace('<script src="wasm_exec.js"></script>',
                                migration +
                                '<script src="wasm_exec.js"></script>', 1)
        with open(index_html, "w", encoding="utf-8") as f:
            f.write(html)
        print("Patched web shell to 4:3 max 960x720 + config migration")

    # Keep the original credits inside the shipped content.
    for name in ("Credits.txt", "README AND CREDITS.txt"):
        src = os.path.join(game, name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(game, "data", name))

    # Replace the demo content with the game content (overlay wins over engine).
    content = os.path.join(fiiight, "content")
    if os.path.isdir(content):
        shutil.rmtree(content)
    os.makedirs(content)
    for d in OVERLAY_DIRS:
        src = os.path.join(game, d)
        if os.path.isdir(src):
            print(f"Overlay {d}/")
            shutil.copytree(src, os.path.join(content, d))
    # Desktop-only / backup clutter that must not ship to the browser.
    for junk in ("data/VSelect_backups",):
        p = os.path.join(content, junk)
        if os.path.isdir(p):
            shutil.rmtree(p)
    # Ship the game's own save/config.ini (Motif=data/system.def,
    # GameWidth/Height 960x720) -- without it the engine defaults to
    # the HD ikemen1 motif at 1280x720 and every screen is wrong.
    # Only config.ini ships, not the author's stats/logs/replays.
    cfg_src = os.path.join(game, "save", "config.ini")
    if os.path.exists(cfg_src):
        with open(cfg_src, encoding="utf-8", errors="replace") as f:
            cfg = f.read()
        cfg = re.sub(r"(?m)^(\s*Motif\s*=\s*).*$",
                     r"\g<1>data/system.def", cfg, count=1)
        cfg = re.sub(r"(?m)^(\s*GameWidth\s*=\s*).*$",
                     r"\g<1>960", cfg, count=1)
        cfg = re.sub(r"(?m)^(\s*GameHeight\s*=\s*).*$",
                     r"\g<1>720", cfg, count=1)
        # BootLoadingMode 0 preloads every portrait/palette/stage
        # preview: in the browser that hydrates the whole 778MB
        # content.zip and makes intro/input crawl (live 2026-12-30).
        # 2 = enter menus immediately, load in background via Range.
        cfg = re.sub(r"(?m)^(\s*BootLoadingMode\s*=\s*).*$",
                     r"\g<1>2", cfg, count=1)
        cfg = re.sub(r"(?m)^(\s*UiRepeatDelay\s*=\s*).*$",
                     r"\g<1>12", cfg, count=1)
        # Familiar P1 keys (arrows + A/S/D/Q/W/E, Enter=start); the
        # author's n/m/comma layout made A act as P2. P2 moves to
        # number row so the two sides never share a key.
        def set_keys(cfg, section, mapping):
            pat = re.compile(r"(?ms)^(\[" + section + r"\].*?)(?=^\[|\Z)")
            m = pat.search(cfg)
            if not m:
                return cfg
            body = m.group(1)
            for key, val in mapping.items():
                body = re.sub(r"(?m)^(\s*" + key + r"\s*=\s*).*$",
                              r"\g<1>" + val, body, count=1)
            return cfg[:m.start(1)] + body + cfg[m.end(1):]
        cfg = set_keys(cfg, "Keys_P1",
                       {"a": "a", "b": "s", "c": "d", "x": "q",
                        "y": "w", "z": "e", "start": "RETURN"})
        cfg = set_keys(cfg, "Keys_P2",
                       {"a": "1", "b": "2", "c": "3", "x": "4",
                        "y": "5", "z": "6", "start": "0"})
        os.makedirs(os.path.join(content, "save"), exist_ok=True)
        with open(os.path.join(content, "save", "config.ini"), "w",
                  encoding="utf-8") as f:
            f.write(cfg)
        print("Shipped save/config.ini (system.def motif, 960x720)")
    removed = 0
    for base, _dirs, files in os.walk(content):
        for fn in files:
            if fn.lower().endswith((".exe", ".dll", ".bak", ".spv")):
                os.remove(os.path.join(base, fn))
                removed += 1
    print(f"Removed {removed} desktop/backup files")
    subprocess.run(["du", "-sh", content], check=False)


if __name__ == "__main__":
    main()
