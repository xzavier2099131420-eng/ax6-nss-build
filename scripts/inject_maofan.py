#!/usr/bin/env python3
"""Download Maofan v1.3.2 packages, unpack into <outdir>, apply Xzavier branding.

Usage: python3 scripts/inject_maofan.py [outdir]   (default: libwrt/files)
"""
import os
import io
import sys
import tarfile
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
out_arg = sys.argv[1] if len(sys.argv) > 1 else "libwrt/files"
OUT = out_arg if os.path.isabs(out_arg) else os.path.join(ROOT, out_arg)
DL = os.path.join(ROOT, ".cache", "maofan")
os.makedirs(OUT, exist_ok=True)
os.makedirs(DL, exist_ok=True)

BASE = "https://github.com/huladabang/luci-theme-maofan/releases/download/v1.3.2/"
ASSETS = [
    "luci-theme-maofan_1.3.2-r1_all.ipk",
    "luci-app-maofan_1.3.2-r1_all.ipk",
    "maofan-data_1.3.2-r1_all.ipk",
    "maofan-stun-linux-arm64",
]


def fetch(name):
    path = os.path.join(DL, name)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        print("downloading", name)
        req = urllib.request.Request(BASE + name, headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(req, timeout=180) as r, open(path, "wb") as f:
            f.write(r.read())
    print("  ok", name, os.path.getsize(path))
    return path


def write_out(rel, data, mode=0o644):
    dst = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.lexists(dst):
        os.unlink(dst)
    with open(dst, "wb") as f:
        f.write(data)
    os.chmod(dst, mode)


def write_link(rel, target):
    dst = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.lexists(dst):
        os.unlink(dst)
    os.symlink(target, dst)


files = {}
for name in ASSETS[:3]:
    ipk = fetch(name)
    t = tarfile.open(ipk, "r:gz")
    for m in t.getmembers():
        if not m.name.endswith("data.tar.gz"):
            continue
        dt = tarfile.open(fileobj=io.BytesIO(t.extractfile(m).read()), mode="r:gz")
        for dm in dt.getmembers():
            p = dm.name.lstrip("./").rstrip("/")
            if not p or p == ".":
                continue
            if dm.isdir():
                continue
            if dm.isfile():
                files[p] = ("f", dt.extractfile(dm).read(), dm.mode & 0o7777 or 0o644)
            elif dm.issym():
                files[p] = ("l", dm.linkname, 0o777)
            else:
                raise RuntimeError(f"unexpected tar entry {dm.type} {p}")

# stun binary
stun = open(fetch("maofan-stun-linux-arm64"), "rb").read()
if len(stun) != 68176:
    print(f"WARN: stun size {len(stun)} != 68176 (release asset changed?)")
files["usr/libexec/maofan-stun"] = ("f", stun, 0o755)
files["etc/rc.d/S95maofan-collector"] = ("l", "../init.d/maofan-collector", 0o777)

# brand_title
cfg = files["etc/config/maofan"][1].decode()
if "option brand_title ''" not in cfg:
    raise SystemExit("brand_title placeholder not found in /etc/config/maofan")
cfg = cfg.replace("option brand_title ''", "option brand_title 'Xzavier OpenWrt'", 1)
files["etc/config/maofan"] = ("f", cfg.encode(), files["etc/config/maofan"][2])

# wallpaper cache (bing, 8 items) shipped from repo assets
wp_path = os.path.join(ROOT, "assets", "wallpapers-cache.json")
wp = open(wp_path, "rb").read()
if not (b'"source":"bing"' in wp.replace(b" ", b"") and wp.count(b'"url"') >= 8):
    raise SystemExit("wallpapers-cache.json sanity failed")
files["etc/maofan/wallpapers-cache.json"] = ("f", wp, 0o644)

# header.ut -> sidebar brand fixed "OpenWrt"
p = "usr/share/ucode/luci/template/themes/maofan/header.ut"
txt = files[p][1].decode()
old = """\tlet custom_brand = uci.get('maofan', 'main', 'brand_title');
\tconst brand_title = striptags((type(custom_brand) == 'string' && length(trim(custom_brand))) ? trim(custom_brand) : (version.distname ?? 'OpenWrt'));"""
if old not in txt:
    raise SystemExit("header.ut brand block not found")
txt = txt.replace(old, "\tconst brand_title = 'OpenWrt';", 1)
files[p] = ("f", txt.encode(), files[p][2])

# sysauth.ut -> login model "Xzavier {{model}}"
p = "usr/share/ucode/luci/template/themes/maofan/sysauth.ut"
txt = files[p][1].decode()
old = '<div class="mf-login-model">{{ entityencode(model, true) }}</div>'
if old not in txt:
    raise SystemExit("sysauth.ut model div not found")
txt = txt.replace(old, '<div class="mf-login-model">Xzavier {{ entityencode(model, true) }}</div>', 1)
files[p] = ("f", txt.encode(), files[p][2])

# dashboard.js -> prefix model with Xzavier
p = "www/luci-static/resources/maofan/dashboard.js"
txt = files[p][1].decode()
old = "var modelName = (s.board && s.board.model) || 'OpenWrt';"
if old not in txt:
    raise SystemExit("dashboard.js model var not found")
new = "var modelName = (s.board && s.board.model) ? (String(s.board.model).indexOf('Xzavier') === 0 ? s.board.model : 'Xzavier ' + s.board.model) : 'OpenWrt';"
txt = txt.replace(old, new, 1)
files[p] = ("f", txt.encode(), files[p][2])

# uci-defaults: activate maofan theme (mediaurlbase + themes registration)
# fullcone default is already enabled by ImmortalWrt firewall4 defaults (option fullcone 1),
# and kmod-nft-fullcone is kept in .config.
theme_uci = """#!/bin/sh
uci -q set luci.themes.Maofan='/luci-static/maofan'
uci -q set luci.main.mediaurlbase='/luci-static/maofan'
uci -q commit luci
exit 0
"""
files["etc/uci-defaults/35-zx-maofan"] = ("f", theme_uci.encode(), 0o755)

# verify required paths
for need in [
    "etc/config/maofan", "etc/uci-defaults/30-luci-theme-maofan", "etc/init.d/maofan-collector",
    "usr/share/maofan/collector.uc", "usr/share/luci/menu.d/zzz-luci-app-maofan.json",
    "www/luci-static/maofan/cascade.css", "www/luci-static/resources/view/maofan/overview.js",
    "usr/libexec/rpcd/maofan", "usr/share/rpcd/acl.d/luci-app-maofan.json",
]:
    if need not in files:
        raise SystemExit(f"missing expected file from packages: {need}")

for rel, v in files.items():
    if v[0] == "f":
        write_out(rel, v[1], v[2])
    else:
        write_link(rel, v[1])

print("injected files:", len(files))
print("OUT =", OUT)
print("brand_title ok, header/sysauth/dashboard patched, uci-defaults written")
