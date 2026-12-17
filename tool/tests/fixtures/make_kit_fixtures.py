# -*- coding: utf-8 -*-
"""Vyrobí kit-X.Y.Z.tar.gz zo starých verzií kitu v histórii gitu (pozri README.md v tomto priečinku).

Spustenie z koreňa kitu: python3 tool/tests/fixtures/make_kit_fixtures.py
Výstup je bajtovo rovnaký pri každom behu. Po prepise histórie commity nemusia existovať; potom sú zdrojom
pravdy samotné tarbally a tento skript len zaznamenáva, ako vznikli.
"""
import gzip
import io
import os
import re
import subprocess
import tarfile

HERE = os.path.dirname(os.path.realpath(__file__))
KIT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
KITS = (("0.1.5", "fbf5954"), ("0.1.6", "1072673"), ("0.1.7", "f11db95"))
# Starý scaffold.py číta z kitu práve tieto štyri cesty; skills/ majú až 0.1.6 a 0.1.7.
KEEP = ("SCHEMA.md", "skills", "template", "tool")
SKIP = ("tool/tests",)
# Prezývka v príklade docstringu `tool/wikitool/query.py` do kitu nepatrí (audit G2). Vzor ju nemenuje, aby
# sa nedostala do repa aspoň tu; nahradí ju rovnako dlhá vymyslená prezývka.
SCRUB = (("tool/wikitool/query.py", re.compile(rb"(tvarom slova `form`\? )[A-Za-z]+ ~ [A-Za-z]+, "),
          rb"\1Dodyho ~ Dody, "),)
MTIME = 1767225600  # 2026-01-01, aby rozbalené súbory nemali dátum 1970


def git(*args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", "-C", KIT] + list(args), stdout=subprocess.PIPE, env=env, check=True).stdout


def make(sha, out):
    names = git("ls-tree", "--name-only", sha).decode().split()
    raw = git("archive", "--format=tar", sha, *[n for n in KEEP if n in names])
    src = tarfile.open(fileobj=io.BytesIO(raw))
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", fileobj=buf, mode="wb", compresslevel=9, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as dst:
            for m in sorted(src.getmembers(), key=lambda m: m.name):
                if m.name == "pax_global_header" or any(m.name == s or m.name.startswith(s + "/") for s in SKIP):
                    continue
                if not (m.isfile() or m.isdir()):
                    raise SystemExit("%s: %s nie je súbor ani priečinok" % (sha, m.name))
                data = src.extractfile(m).read() if m.isfile() else b""
                for path, pattern, new in SCRUB:
                    if m.name == path:
                        data, count = pattern.subn(new, data)
                        if count != 1:
                            raise SystemExit("%s: %s: vzor na očistenie sa našiel %d-krát" % (sha, path, count))
                info = tarfile.TarInfo(m.name)
                info.type, info.mode, info.size, info.mtime = m.type, m.mode & 0o755, len(data), MTIME
                dst.addfile(info, io.BytesIO(data) if m.isfile() else None)
    with open(out, "wb") as f:
        f.write(buf.getvalue())


if __name__ == "__main__":
    for version, sha in KITS:
        make(sha, os.path.join(HERE, "kit-%s.tar.gz" % version))
