#!/usr/bin/env python3
"""Comprovador d'abans i després (elarasocial.com).

Ús:
  python3 -I tools/comprova-abans-despres.py desa docs /ruta/abans.json
  python3 -I tools/comprova-abans-despres.py compara /ruta/abans.json /ruta/despres.json [pagina ...]

«desa» recorre tots els index.html de docs/ i guarda, de cada pàgina: el text visible (sense el contingut dels <svg>,
<script> i <style>), els enllaços (href dels <a>), els ids, l'ordre dels títols (h1-h4), els formularis incrustats
(iframe) i els títols/descripcions dels <svg> (a part).
«compara» diu què ha canviat: text, enllaços, ids, títols i formularis; els textos alternatius dels <svg> nous
(role="img" amb <title> i <desc>) es compten a part, perquè són nous per disseny.
Surt amb codi 1 si hi ha diferències de text, enllaços, ids, títols o formularis a pàgines no indicades.
"""
import json, re, sys
from html.parser import HTMLParser
from pathlib import Path


class P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.hrefs, self.ids, self.heads, self.iframes, self.svgalt = [], [], [], [], [], []
        self.skip = 0          # dins de script/style
        self.svg = 0           # dins d'un <svg>
        self.svg_cur = None
        self.head = None
        self.in_head = False   # <head>: no compta com a text visible (el <title> sí que es guarda a part)
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "head": self.in_head = True
        if tag == "title" and self.in_head: self.in_title = True
        if tag in ("script", "style"): self.skip += 1
        if tag == "svg":
            self.svg += 1
            if self.svg == 1: self.svg_cur = {"role": a.get("role"), "title": "", "desc": ""}
        if self.svg and tag in ("title", "desc"): self.svg_cur["_in"] = tag
        if a.get("id"): self.ids.append(a["id"])
        if tag == "a" and a.get("href"): self.hrefs.append(a["href"])
        if tag == "iframe": self.iframes.append(a.get("src", ""))
        if tag in ("h1", "h2", "h3", "h4"): self.head = [tag, ""]

    def handle_endtag(self, tag):
        if tag == "head": self.in_head = False
        if tag == "title": self.in_title = False
        if tag in ("script", "style") and self.skip: self.skip -= 1
        if self.svg and tag in ("title", "desc") and self.svg_cur: self.svg_cur.pop("_in", None)
        if tag == "svg" and self.svg:
            self.svg -= 1
            if self.svg == 0 and self.svg_cur is not None:
                if self.svg_cur.get("role") == "img" or self.svg_cur["title"] or self.svg_cur["desc"]:
                    self.svgalt.append({k: v for k, v in self.svg_cur.items() if k != "_in"})
                self.svg_cur = None
        if tag in ("h1", "h2", "h3", "h4") and self.head:
            if not self.svg: self.heads.append(f"{self.head[0]}: {' '.join(self.head[1].split())}")
            self.head = None

    def handle_data(self, d):
        if self.in_title: self.title += d
        if self.in_head or self.skip: return
        if self.svg:
            if self.svg_cur and self.svg_cur.get("_in"): self.svg_cur[self.svg_cur["_in"]] += d
            return
        if self.head is not None: self.head[1] += d
        if d.strip(): self.text.append(" ".join(d.split()))


def pagina(path):
    p = P(); p.feed(path.read_text(encoding="utf-8"))
    return {"text": p.text, "hrefs": p.hrefs, "ids": sorted(set(p.ids)), "heads": p.heads, "iframes": p.iframes, "svgalt": p.svgalt, "title": " ".join(p.title.split())}


def desa(docs, out):
    docs = Path(docs); r = {}
    for f in sorted(docs.rglob("index.html")):
        r["/" + str(f.parent.relative_to(docs)).strip(".") + "/" if f.parent != docs else "/"] = pagina(f)
    Path(out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Desades {len(r)} pàgines a {out}")


def compara(a, b, permeses):
    A, B = json.loads(Path(a).read_text(encoding="utf-8")), json.loads(Path(b).read_text(encoding="utf-8"))
    mal = 0
    for k in sorted(set(A) | set(B)):
        if k not in A or k not in B:
            print(f"{'NOVA' if k not in A else 'BAIXA'}: {k}"); mal += 1; continue
        x, y = A[k], B[k]
        dif = []
        for camp in ("title", "text", "hrefs", "heads", "iframes"):
            if x[camp] != y[camp]:
                dif.append(camp)
        idx = set(x["ids"]) ^ set(y["ids"])
        # Els ids que només afegim (p. ex. per a una ranura o una banda) es mostren a part
        perduts = set(x["ids"]) - set(y["ids"])
        nous = set(y["ids"]) - set(x["ids"])
        if perduts: dif.append("ids perduts")
        ok = any(k.strip("/") == p.strip("/") for p in permeses)
        if dif and not ok:
            mal += 1
        marca = "  (permès)" if dif and ok else ""
        nsvg = len(y["svgalt"]) - len(x["svgalt"])
        if dif or nous or nsvg:
            print(f"{k}: {', '.join(dif) or 'sense canvis de text'}{marca}" + (f"; svg amb títol: {nsvg:+d}" if nsvg else "") + (f"; ids nous: {sorted(nous)}" if nous else "") + (f"; ids perduts: {sorted(perduts)}" if perduts else ""))
            for camp in ("title", "text", "hrefs", "heads", "iframes"):
                if x[camp] != y[camp] and not ok:
                    sa, sb = (x[camp], y[camp]) if camp != "title" else ([x[camp]], [y[camp]])
                    for t in [t for t in sa if t not in sb][:6]: print(f"   - {camp}: {t[:140]}")
                    for t in [t for t in sb if t not in sa][:6]: print(f"   + {camp}: {t[:140]}")
    print("TOT BÉ: cap canvi de text, enllaços, ids ni formularis fora del que es permet." if not mal else f"HI HA {mal} PÀGINES AMB DIFERÈNCIES FORA DE LES PERMESES.")
    return 1 if mal else 0


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "desa": desa(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 4 and sys.argv[1] == "compara": sys.exit(compara(sys.argv[2], sys.argv[3], sys.argv[4:]))
    else: print(__doc__)
