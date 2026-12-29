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
