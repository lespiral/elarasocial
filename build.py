#!/usr/bin/env python3
"""Genera la web estàtica d'Elara Social a la carpeta docs/.

Ús:  python3 build.py

Fa servir el mateix sistema que la web de Camins d'Esperança [Activa]
(lespiral/esperancaactiva): dades en JSON, plantilles Jinja i un sol full d'estils.

- data/site.json: el nom, l'adreça pública, el menú, el contacte, el peu i la pàgina d'inici.
- data/pages/<adreça>.json: una pàgina per fitxer (vegeu el README).
- data/es/: la versió en castellà (/es/), amb les adreces en castellà. Cada pàgina i article porta
  "ca": l'adreça de la mateixa pàgina en català. Els textos de les plantilles i de les infografies
  es tradueixen a data/es/plantilles.json (vegeu el README).

L'adreça pública i si la web ha de sortir als cercadors es configuren a
data/site.json, a "publish": {"url": ..., "index": true/false}.
"""
import json, os, re, shutil, sys, time, unicodedata
from pathlib import Path
from urllib.parse import urlparse
from jinja2 import Environment, FileSystemLoader, select_autoescape, TemplateNotFound
from markupsafe import Markup, escape

ROOT = Path(__file__).resolve().parent
PENDENT = re.compile(r"\[(?:PENDENT|Per confirmar)[^\]]*\]")   # [PENDENT], [PENDENT: què falta] o [Per confirmar: ...]
DATA, SRC, OUT = ROOT / "data", ROOT / "src", ROOT / "docs"

ICONS = json.loads((SRC / "icons.json").read_text(encoding="utf-8"))

# Tipus de secció que saben pintar les plantilles (src/templates/parts.html, macro «section»)
SECTION_TYPES = {"text", "cards", "list", "faq", "note", "infografia", "cta", "contact", "form", "reviews", "articles",
                 "doors", "steps", "formats", "feature", "strip", "offers", "prices", "ribbon", "flow", "gains", "limits", "durades", "arcs", "preview", "compare", "tilecards"}

# Formulari de Google inserit a la pàgina (les respostes continuen arribant al compte que el va crear)
FORM_URL = "https://docs.google.com/forms/d/e/{}/viewform"


def icon(name, cls=None):
    vb = ICONS.get(name + "__vb", "0 0 256 256")
    c = "i" + (" " + cls if cls else "")
    return Markup(f'<svg class="{c}" viewBox="{vb}" fill="currentColor" aria-hidden="true" focusable="false">{ICONS[name]}</svg>')


def slugify(s):
    s = s.replace("l·l", "ll").replace("L·L", "LL")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def html(s):
    """Els camps acabats en _html són HTML escrit per nosaltres (enllaços, negretes): es pinten tal qual."""
    return Markup(s) if s else s


BOLD = re.compile(r"\*\*(.+?)\*\*")
MARK = re.compile(r"==(.+?)==")  # ==text== → <mark class="clau"> (subratllat de marca; doc de l'Aleix 9/12/2026)


def _inline(s):
    s = BOLD.sub(r"<strong>\1</strong>", s)
    return MARK.sub(r'<mark class="clau">\1</mark>', s)


def bold(v):
    """**text** en qualsevol text d'una secció → negreta. Recorre llistes, targetes i preguntes."""
    if isinstance(v, Markup):
        return Markup(_inline(str(v))) if ("**" in v or "==" in v) else v
    if isinstance(v, str):
        return Markup(_inline(str(escape(v)))) if ("**" in v or "==" in v) else v
    if isinstance(v, list):
        return [bold(x) for x in v]
    if isinstance(v, tuple):
        return tuple(bold(x) for x in v)
    if isinstance(v, dict):
        return {k: (bold(x) if k not in ("id", "href", "icon", "type", "form", "url", "name", "variant", "band", "src") else x) for k, x in v.items()}
    return v


# Icona de cada proposta, perquè les targetes que hi porten la tinguin sense haver-la d'escriure a cada pàgina.
# Una targeta amb "icon" propi la manté; amb "icon": "" no en porta cap.
CARD_ICONS = {
    "7-passes-cap-a-lesperanca-activa": "steps",
    "7-passes-cap-a-lesperanca-activa-comunitats": "steps",
    "acompanyament-individual": "hand-heart",
    "el-treball-que-reconnecta": "tree",
    "grup-regular-de-el-treball-que-reconnecta": "moon-stars",
    "burnout": "campfire",
    "contacte": "chat-circle-dots",
    "xn--esperanaactiva-mjb.cat": "map-trifold",
    "esperanzaactiva.org": "map-trifold",
    # Els quatre cursos de les 7 passes (Thinkific)
    "Quan-sostenir-la-vida": "plant",
    "Quan-el-mon-et-preocupa": "globe",
    "Quan-cuidar-nos": "users-three",
    "Quan-la-vida-et-desborda": "cloud-rain",
}


def card_icon(href, lang="ca"):
    if not href:
        return None
    page = href.split("#")[0].strip("/")
    page = TO_CA.get(lang, {}).get(page, page)
    if page in CARD_ICONS:
        return CARD_ICONS[page]
    for k, v in CARD_ICONS.items():
        if k in href:
            return v
    return None


# Icona de les llistes de les seccions de text, segons el títol ("list_icon" a la secció per triar-ne una altra)
LIST_ICONS = [("explorarem", "compass"), ("practicarem", "footprints"), ("emportar", "leaf"), ("treballarem", "hand-heart"),
              ("llevar", "leaf"), ("trabajaremos", "hand-heart")]   # «exploraremos» i «practicaremos» ja hi són


def list_icon(title):
    t = (title or "").lower()
    return next((ic for k, ic in LIST_ICONS if k in t), "check")


# Quadre de dades d'una proposta (nota "info"): cada línia amb la seva icona i els preus en negreta
PRICE = re.compile(r"(\d+(?:,\d+)?(?:\s?/\s?\d+(?:,\d+)?)*\s?€)")


def note_rows(paragraphs):
    rows = []
    for p in paragraphs or []:
        t = str(p)
        ic = "coins" if "€" in t else "users" if "participant" in t else "calendar-dots"
        h = t if isinstance(p, Markup) else str(escape(t))
        rows.append({"icon": ic, "html": Markup(PRICE.sub(r"<strong>\1</strong>", h))})
    return rows


errors = []

# ---------- Preus: una sola font ----------
# Els preus d'una proposta són al seu JSON català (data/pages/<proposta>.json, camp "prices"). Les pàgines que els mostren
# (secció "prices", p. ex. Persones) els llegeixen d'allà, i build.py comprova que el text de «Durada i preus» de la
# proposta (en català i en castellà) digui el mateix. A la proposta en castellà, "prices": {"labels": [...]} només
# tradueix els rètols de cada opció.
PRICES = {}
PRICE_WHERE = {}
# Les tres durades de la pàgina única d'El Treball que Reconnecta (data/pages/el-treball-que-reconnecta.json, "prices": una opció per durada, en aquest ordre)
TQR_SLUG = "el-treball-que-reconnecta"
TQR_FORMATS = ["taller", "cicle", "cap-de-setmana"]


def fmt_price(v):
    return str(int(v)) if float(v) == int(v) else f"{v:.2f}".replace(".", ",")


def collect_prices(raw):
    for f, p in raw["ca"][1]:
        if p.get("prices"):
            PRICES[p["slug"]] = p["prices"]["options"]
            PRICE_WHERE[p["slug"]] = f.relative_to(ROOT)


def info_text(sections):
    """El text de «Durada i preus»: la nota «dades» d'una proposta o, a la pàgina del Treball que Reconnecta, les «dades» de cada durada."""
    out = []
    for s in sections or []:
        if s.get("type") == "note" and s.get("id") == "dades":
            out += s.get("paragraphs") or []
        if s.get("type") == "durades":
            for it in s.get("items", []):
                out += it.get("dades") or []
    return " ".join(out)


def price_range(slug):
    """«31–179» (el preu més baix i el més alt de totes les opcions d'una proposta)."""
    vals = [v for o in PRICES.get(slug, []) for v in o["values"]]
    return f"{fmt_price(min(vals))}–{fmt_price(max(vals))} €" if vals else ""


def check_prices(raw):
    """Els números dels preus han de sortir al text de «Durada i preus» (id «dades») de la proposta, en totes les llengües."""
    for lang, (s, pgs, arts) in raw.items():
        for f, p in pgs:
            ca = p["slug"] if lang == "ca" else p.get("ca")
            txt = info_text(p.get("sections"))
            # Si la pàgina ja no porta cap bloc de preus ("durades" o nota «dades»), els preus només viuen a "prices" (Persones) i no hi ha res a comparar
            has_info = any(x.get("type") == "durades" or (x.get("type") == "note" and x.get("id") == "dades") for x in p.get("sections") or [])
            if "€" in txt and ca not in PRICES:
                errors.append(f"{f.relative_to(ROOT)}: «dades» porta preus però la proposta no té \"prices\" a {ca}.json (la pàgina Persones no els podria agafar)")
            for o in PRICES.get(ca, []) if "€" in txt or (lang == "ca" and has_info) else []:
                for v in o["values"]:
                    if not re.search(r"(?<![\d,.])" + re.escape(fmt_price(v)) + r"(?![\d,])", txt):
                        errors.append(f"{f.relative_to(ROOT)}: el preu {fmt_price(v)} € ({o['label']}) de \"prices\" no surt al text de «dades»")
            if lang != "ca" and ca in PRICES:
                lab = (p.get("prices") or {}).get("labels")
                if not lab and any(o.get("label") for o in PRICES[ca]):
                    errors.append(f"{f.relative_to(ROOT)}: falten els rètols en aquesta llengua: \"prices\": {{\"labels\": [...]}}")
                if lab and len(lab) != len(PRICES[ca]):
                    errors.append(f"{f.relative_to(ROOT)}: \"prices.labels\" ha de tenir {len(PRICES[ca])} rètols")


def price_rows(slug, lang, where):
    """Les files de preus d'una proposta [{label, values: ["60 €", ...]}], amb els rètols de la llengua."""
    if slug not in PRICES:
        errors.append(f"{where}: la proposta «{slug}» no té \"prices\"")
        return []
    labels = None
    if lang != "ca":
        es = next((p for f, p in raw[lang][1] if p.get("ca") == slug), None)
        labels = (es or {}).get("prices", {}).get("labels") if es else None
    rows = []
    for i, o in enumerate(PRICES[slug]):
        rows.append({"label": labels[i] if labels else o.get("label"), "values": [fmt_price(v) + " €" for v in o["values"]]})
    return rows


# Fotos realistes (doc 75): src/img/fotos/<nom>-<amplada>.webp + fotos.json (amplades i mida de la més gran). Es fan servir amb {"src": "<nom>", "alt": "…", "pos": "center 15%"}
PHOTOS = json.loads((SRC / "img" / "fotos" / "fotos.json").read_text(encoding="utf-8")) if (SRC / "img" / "fotos" / "fotos.json").exists() else {}


# Imatge de previsualització en compartir enllaços (doc 81): JPG 1200×630 (<300 KB) generat en construir la web a partir de la foto de capçalera de cada pàgina
# (la de l'article als articles; la de la portada a les pàgines sense foto). Una sola font: si la foto canvia, el retall es refà. Es desa a assets/img/og/og-elara-<foto>.jpg.
OG_W, OG_H, OG_MAX = 1200, 630, 290 * 1024
OG_FILES = {}
# Noms neutres per als fitxers (els mateixos a la versió catalana i a la castellana; així no semblen restes de català a /es/)
OG_NAMES = {"elara-inici-capcalera-v2": "home", "elara-sobre-nosaltres-capcalera-v3": "about", "elara-que-fem_capcalera": "services", "elara-persones_capcalera": "people",
            "elara-entitats-capcalera-v2": "organisations", "centre-escola_capcalera": "schools", "centre-salut_capcalera": "health", "centre-entitat_capcalera": "groups",
            "centre-administracio_capcalera": "administration", "portada_parc": "park", "elara-camins-capcalera": "camins", "elara-articles-capcalera-v2": "articles",
            "elara-contacte-capcalera-v2": "contact", "elara-articles-sostenir-el-mon": "article-sostenir-el-mon", "elara-articles-facilito-tqr": "article-facilito-tqr"}


def og_focal(pos):
    """«left center», «60% 40%», «center 15%» → (x, y) entre 0 i 1: el punt focal del retall."""
    f = []
    for tok, default in zip((pos or "center center").split()[:2], (0.5, 0.5)):
        f.append({"left": 0.0, "top": 0.0, "center": 0.5, "right": 1.0, "bottom": 1.0}.get(tok, float(tok[:-1]) / 100 if tok.endswith("%") else default))
    return (f + [0.5, 0.5])[:2]


def og_jpg(p):
    """Genera (una vegada) el JPG de previsualització d'una foto {"src","alt","pos"} i en retorna el nom."""
    name = "og-elara-" + OG_NAMES.get(p["src"], re.sub(r"^elara-", "", p["src"])) + ".jpg"
    if name in OG_FILES:
        return name
    from PIL import Image
    import io
    m = PHOTOS[p["src"]]
    im = Image.open(SRC / "img" / "fotos" / f"{p['src']}-{max(m['widths'])}.webp").convert("RGB")
    w, h = im.size
    cw, ch = (w, round(w * OG_H / OG_W)) if w * OG_H >= h * OG_W else (round(h * OG_W / OG_H), h)   # el retall més gran amb proporció 1200:630
    cw, ch = min(cw, w), min(ch, h)
    fx, fy = og_focal(p.get("pos"))
    x = round((w - cw) * fx); y = round((h - ch) * fy)
    im = im.crop((x, y, x + cw, y + ch)).resize((OG_W, OG_H), Image.LANCZOS)
    for q in range(90, 55, -4):
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
        if buf.tell() <= OG_MAX:
            break
    OG_FILES[name] = buf.getvalue()
    return name


# Dibuixos que ja no es pinten perquè una foto els substitueix (es conserven a src/templates/escenes/ per poder-los tornar a posar): no compten com a «plantilles que no es fan servir»
REPLACED = set()


def photo_info(p, aroot=""):
    """Les dades d'una foto per a la plantilla: src, srcset, amplada i alçada de la més gran, alt i object-position."""
    m = PHOTOS[p["src"]]
    base = f"{aroot}assets/img/fotos/{p['src']}"
    return {"src": f"{base}-{m['widths'][len(m['widths']) // 2]}.webp",
            "srcset": ", ".join(f"{base}-{w}.webp {w}w" for w in m["widths"]),
            "w": m["w"], "h": m["h"], "alt": p["alt"], "pos": p.get("pos")}


def check_photo(p, where):
    """Una foto ha de portar src (conegut a fotos.json) i alt."""
    if not isinstance(p, dict) or p.get("src") not in PHOTOS:
        errors.append(f"{where}: la foto {p.get('src') if isinstance(p, dict) else p!r} no és a src/img/fotos/fotos.json")
    elif not p.get("alt"):
        errors.append(f"{where}: la foto «{p['src']}» no porta «alt»")


def prepare_sections(sections, where, lang="ca"):
    """Revisa les seccions d'una pàgina i hi posa un id per enllaçar-hi (/pagina/#el-titol)."""
    ids = []
    for i, s in enumerate(sections or []):
        t = s.get("type")
        if t not in SECTION_TYPES:
            errors.append(f"{where}: la secció {i + 1} té un tipus desconegut ({t!r}). Tipus possibles: {', '.join(sorted(SECTION_TYPES))}")
            continue
        s["id"] = s.get("id") or (slugify(s["title"]) if s.get("title") else f"seccio-{i + 1}")
        ids.append(s["id"])
        for x in s.get("external") or []:
            check_photo(x.get("photo"), f"{where}: «{x.get('title')}»")
            if not x.get("href"):
                errors.append(f"{where}: la fitxa «{x.get('title')}» no porta «href»")
        for k in list(s):
            if k.endswith("_html"):
                s[k] = html(s[k])
        # Amb "html": true, els paràgrafs i les llistes poden portar <strong>, <a>, etc.
        if s.get("html"):
            for k in ("paragraphs", "list", "after"):
                s[k] = [html(p) for p in s.get(k) or []]
            for it in s.get("items", []) if t == "cards" else []:
                for k in ("paragraphs", "list"):
                    it[k] = [html(p) for p in it.get(k) or []]
        if t == "form":
            for fm in s.get("forms", []):
                if not re.fullmatch(r"1FAIpQL[\w-]{40,60}", fm.get("form", "")):
                    errors.append(f"{where}: el formulari «{fm.get('label')}» ha de portar el codi del formulari publicat (comença per 1FAIpQL)")
                fm["url"] = FORM_URL.format(fm.get("form", ""))
        if t == "faq":
            s["items"] = [(q, html(a), slugify(q)) for q, a in s.get("items", [])]
        # Una infografia sola (tipus "infografia", amb "name") o sota el títol d'una altra secció ("infografia": "<nom>")
        for name in [s.get("name")] if t == "infografia" else [s.get("infografia")] if s.get("infografia") else []:
            f = SRC / "templates" / "infografies" / f"infografia-{name}.html"
            if not f.exists():
                errors.append(f"{where}: no trobo la infografia {f.relative_to(ROOT)}")
        if s.get("scene") and not (SRC / "templates" / "infografies" / f"infografia-{s['scene']}.html").exists():
            errors.append(f"{where}: no trobo l'escena src/templates/infografies/infografia-{s['scene']}.html")
        # Foto en lloc del dibuix d'una targeta, porta o fitxa de curs (clau "img" a l'element; el dibuix es manté al JSON per poder-lo tornar a posar)
        for it in s.get("items", []) if t in ("cards", "list", "doors") else []:
            if isinstance(it, dict) and it.get("img"):
                check_photo(it["img"], f"{where}: «{it.get('title')}»")
                if it.get("curs"):
                    if (SRC / "templates" / "escenes" / f"curs-{it['curs']}.html").exists():
                        REPLACED.add(f"escenes/curs-{it['curs']}.html")
                elif it.get("band"):
                    REPLACED.add(f"escenes/{'door' if t == 'doors' else 'band'}-{it['band']}.html")
        # Material descarregable (clau "downloads" d'una secció): cada PDF enllaçat ha d'existir a src/descarregables/
        for it in (s.get("downloads") or {}).get("items", []):
            for lk in it.get("links", []):
                if not lk.get("href", "").startswith("assets/descarregables/") or not (SRC / "descarregables" / lk["href"].split("/")[-1]).exists():
                    errors.append(f"{where}: el descarregable {lk.get('href')!r} no és a src/descarregables/")
        # C4 · Ranures d'imatge en arc: només es mostren si la imatge és a src/img/ (cap quadre buit mentre no hi sigui)
        ranures = [a for a in ([s["side_arc"]] if s.get("side_arc") else []) + (s.get("images") or [])]
        for k, a in enumerate(ranures):
            for key in ("src", "alt", "w", "h"):
                if not a.get(key):
                    errors.append(f"{where}: la ranura d'imatge de «{s.get('title') or s['id']}» no porta «{key}»")
            a["id"] = f"slot-{s['id']}-{k}"
        if t == "arcs":
            s["images"] = [a for a in s.get("images") or [] if a.get("src") and (SRC / "img" / a["src"]).exists()]
        if s.get("side_arc") and not (SRC / "img" / s["side_arc"].get("src", "-")).exists():
            s["side_arc"] = None
        for it in s.get("items", []) if t in ("cards", "list") else []:
            if isinstance(it, dict) and it.get("mini") and not (SRC / "templates" / "escenes" / f"mini-{it['mini']}.html").exists():
                errors.append(f"{where}: no trobo el mini-dibuix de targeta src/templates/escenes/mini-{it['mini']}.html")
            if isinstance(it, dict) and "href" in it and not str(it["href"] or "").strip():
                errors.append(f"{where}: la targeta «{it.get('title')}» té un enllaç buit")
            if isinstance(it, dict) and it.get("curs") and not it.get("img") and not (SRC / "templates" / "escenes" / f"curs-{it['curs']}.html").exists():
                errors.append(f"{where}: no trobo el dibuix de fitxa de curs src/templates/escenes/curs-{it['curs']}.html")
            if isinstance(it, dict) and it.get("band") and not (SRC / "templates" / "escenes" / f"band-{it['band']}.html").exists():
                errors.append(f"{where}: no trobo l'escena de targeta src/templates/escenes/band-{it['band']}.html")
            if isinstance(it, dict) and "icon" not in it and card_icon(it.get("href"), lang):
                it["icon"] = card_icon(it.get("href"), lang)
            if isinstance(it, dict) and it.get("photo") and not (SRC / "img" / it["photo"]).exists():
                errors.append(f"{where}: no trobo la foto src/img/{it['photo']}")
            if isinstance(it, dict) and it.get("icon") and it["icon"] not in ICONS:
                errors.append(f"{where}: la icona {it['icon']!r} no és a src/icons.json")
        for mk in s.get("list_marks") or []:
            if mk.get("icon") not in ICONS:
                errors.append(f"{where}: la icona {mk.get('icon')!r} (list_marks) no és a src/icons.json")
        if t == "text" and s.get("list"):
            s["list_icon"] = s.get("list_icon") or list_icon(s.get("title"))
            if s["list_icon"] not in ICONS:
                errors.append(f"{where}: la icona {s['list_icon']!r} no és a src/icons.json")
        if t in ("offers", "prices"):
            for g in s.get("groups", []):
                for it in g.get("items", []):
                    if it.get("page"):
                        if it["page"] not in slugs_ca:
                            errors.append(f"{where}: «page» {it['page']!r} no és una pàgina catalana")
                        elif t == "prices" and not it.get("price_text"):
                            it["price_rows"] = price_rows(it["page"], lang, where)
                    if it.get("scene") and it["scene"] not in ESCENES:
                        errors.append(f"{where}: l'escena {it['scene']!r} no existeix")
        if t == "formats":
            for it in s.get("items", []):
                if it.get("scene") and it["scene"] not in ESCENES:
                    errors.append(f"{where}: l'escena {it['scene']!r} no existeix")
                # "prices": "<proposta>" → els preus d'aquella proposta (una sola font); "range": "<proposta>" → «31–179 €» al capçal
                if it.get("prices"):
                    it["price_rows"] = price_rows(it["prices"], lang, where)
                if it.get("range"):
                    it["range_text"] = price_range(it["range"]) + (" " + it["range_suffix"] if it.get("range_suffix") else "")
        if t == "durades":
            keys = [it.get("key") for it in s.get("items", [])]
            if len(set(keys)) != len(keys) or any(k not in TQR_FORMATS for k in keys):
                errors.append(f"{where}: les durades han de ser {', '.join(TQR_FORMATS)} (cada una una vegada)")
            if s.get("default") and s.get("default") not in keys:
                errors.append(f"{where}: \"default\" ha de ser una de les durades ({', '.join(map(str, keys))}) o anar buit (cap durada triada)")
            for it in s.get("items", []):
                it["rows"] = note_rows(bold(it.get("dades")))
        if s.get("durada") and s["durada"] not in TQR_FORMATS:
            errors.append(f"{where}: la secció «{s.get('title') or s['id']}» té una durada desconeguda ({s['durada']!r})")
        if t == "flow":
            for it in s.get("items", []):
                if it.get("icon") not in ICONS:
                    errors.append(f"{where}: la icona {it.get('icon')!r} no és a src/icons.json")
        if t == "strip":
            for pe in s.get("people", []):
                if not (SRC / "img" / pe["photo"]).exists():
                    errors.append(f"{where}: no trobo la foto src/img/{pe['photo']}")
        if t == "note" and s.get("style", "info") == "info":
            s["rows"] = note_rows(bold(s.get("paragraphs")))
        for k in list(s):
            if k not in ("rows",):
                s[k] = bold(s[k]) if k not in ("id", "type", "band", "infografia", "variant", "name", "edifici", "lloc", "list_icon", "style", "align", "mod", "layout", "images", "side_arc") else s[k]
    # Seccions que només es veuen amb una durada (pàgina d'El Treball que Reconnecta): la de la durada per defecte surt oberta
    dd = next((x.get("default") or "" for x in sections or [] if x.get("type") == "durades"), "")
    for x in sections or []:
        if x.get("durada"):
            x["durada_on"] = bool(dd) and x["durada"] == dd
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        errors.append(f"{where}: seccions amb el mateix id {sorted(dup)}: posa'ls un \"id\" diferent")
    return sections or []


site = json.loads((DATA / "site.json").read_text(encoding="utf-8"))
SITE_URL = site["publish"]["url"].rstrip("/") + "/"
NOINDEX = not site["publish"].get("index", False)
BASE = urlparse(SITE_URL).path or "/"   # p. ex. /elarasocial/ a GitHub Pages, / amb domini propi

# Llengües: el català a l'arrel (/) i el castellà a /es/, amb les seves adreces.
# data/es/ té la mateixa forma que data/: site.json (només el que canvia), pages/ i articles/.
LANGS = {
    "ca": {"prefix": "", "data": DATA, "locale": "ca_ES", "short": "CA", "name": "Català"},
    "es": {"prefix": "es/", "data": DATA / "es", "locale": "es_ES", "short": "ES", "name": "Castellano"},
}
LANGS = {k: v for k, v in LANGS.items() if k == "ca" or (v["data"] / "site.json").exists()}
TO_CA = {}       # adreça en una llengua → adreça en català (per a les icones de les targetes)
FROM_CA = {}     # adreça en català → adreça en cada llengua (per al selector de llengua i hreflang)

MESOS = {
    "ca": ["gener", "febrer", "març", "abril", "maig", "juny", "juliol", "agost", "setembre", "octubre", "novembre", "desembre"],
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"],
}


def data_llarga(iso, lang="ca"):
    y, m, d = (int(x) for x in iso.split("-"))
    mes = MESOS[lang][m - 1]
    if lang == "es":
        return f"{d} de {mes} de {y}"
    return f"{d} {'d’' if mes[0] in 'ao' else 'de '}{mes} de {y}"


def merge(base, over):
    """data/es/site.json només porta el que canvia: els diccionaris es barregen, la resta se substitueix."""
    out = dict(base)
    for k, v in over.items():
        out[k] = merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load_lang(lang):
    L = LANGS[lang]
    d = L["data"]
    s = site if lang == "ca" else merge(site, json.loads((d / "site.json").read_text(encoding="utf-8")))
    if lang != "ca":
        # Les adreces antigues de WordPress només són en català; en castellà, data/es/site.json només porta
        # les de les pàgines que han canviat d'adreça (p. ex. /es/organizaciones/ → /es/entidades/#equipo)
        s["redirects"] = json.loads((d / "site.json").read_text(encoding="utf-8")).get("redirects", {})
    pgs = []
    for f in sorted((d / "pages").glob("*.json")):
        p = json.loads(f.read_text(encoding="utf-8"))
        # "despublicada": true → la pàgina es queda al repositori (font i dades) però no es genera ni surt al sitemap;
        # per tornar-la a publicar, n'hi ha prou amb treure la clau
        if p.get("despublicada"):
            continue
        # Adreces amb subcarpeta (p. ex. /entitats/camins/): el fitxer porta «--» en lloc de «/» (entitats--camins.json)
        p.setdefault("slug", f.stem.replace("--", "/"))
        if p["slug"] != f.stem.replace("--", "/"):
            errors.append(f"{f.relative_to(ROOT)}: el camp slug ({p['slug']}) ha de ser igual que el nom del fitxer (amb «--» per a «/»)")
        pgs.append((f, p))
    arts = []
    for f in sorted((d / "articles").glob("*.json")) if (d / "articles").exists() else []:
        a = json.loads(f.read_text(encoding="utf-8"))
        a["slug"] = f.stem
        arts.append((f, a))
    return s, pgs, arts


raw = {lang: load_lang(lang) for lang in LANGS}

# Les pàgines de cada llengua diuen quina és la seva en català ("ca"): així el selector porta a la mateixa pàgina
ca_slugs = {p["slug"] for _, p in raw["ca"][1]} | {a["slug"] for _, a in raw["ca"][2]}
slugs_ca = ca_slugs
collect_prices(raw)
check_prices(raw)
for lang in LANGS:
    TO_CA[lang], FROM_CA[lang] = {}, {"": ""}
    for f, x in raw[lang][1] + raw[lang][2]:
        ca = x["slug"] if lang == "ca" else x.get("ca")
        if lang != "ca" and ca not in ca_slugs:
            errors.append(f"{f.relative_to(ROOT)}: \"ca\" ha de ser l'adreça de la mateixa pàgina en català (ara: {ca!r})")
            continue
        TO_CA[lang][x["slug"]] = ca
        FROM_CA[lang][ca] = x["slug"]
for lang in LANGS:
    if lang != "ca":
        falten = sorted(ca_slugs - set(FROM_CA[lang]))
        if falten:
            print(f"Avís: aquestes pàgines encara no tenen versió {LANGS[lang]['name']}: {', '.join(falten)}")

ESCENES = {a or b for a, b in re.findall(r'SCENES(?:\.([\w]+)|\["([\w-]+)"\])\s*=', (SRC / "templates" / "infografies" / "infografia-metafora.html").read_text(encoding="utf-8"))}

LANG = {}
for lang in LANGS:
    s, pgs, arts = raw[lang]
    home = s["home"]
    home["sections"] = prepare_sections(home.get("sections"), f"data/{LANGS[lang]['prefix']}site.json (home)", lang)
    if home.get("arc") and not (SRC / "templates" / "escenes" / f"arc-{home['arc']}.html").exists():
        errors.append(f"data/{LANGS[lang]['prefix']}site.json (home): no trobo l'escena d'arc src/templates/escenes/arc-{home['arc']}.html")
    pages = []
    for f, p in pgs:
        p["sections"] = prepare_sections(p.get("sections"), str(f.relative_to(ROOT)), lang)
        # "metafora": {"name": ..., "text": ...}: l'escena petita sota el títol (src/templates/infografies/infografia-metafora.html)
        if p.get("arc") and not (SRC / "templates" / "escenes" / f"arc-{p['arc']}.html").exists():
            errors.append(f"{f.relative_to(ROOT)}: no trobo l'escena d'arc src/templates/escenes/arc-{p['arc']}.html")
        if p.get("head_photo"):
            check_photo(p["head_photo"], f"{f.relative_to(ROOT)} (head_photo)")
            if p.get("arc"):
                REPLACED.add(f"escenes/arc-{p['arc']}.html")
        if p.get("metafora") and p["metafora"].get("name") not in ESCENES:
            errors.append(f"{f.relative_to(ROOT)}: l'escena «{p['metafora'].get('name')}» de \"metafora\" no existeix (n'hi ha: {', '.join(sorted(ESCENES))})")
        pages.append(p)
    slugs = {p["slug"] for p in pages}
    # Articles: data/articles/<adreça>.json → /<adreça>/ (les mateixes adreces que a WordPress)
    articles = []
    for f, a in arts:
        if a["slug"] in slugs:
            errors.append(f"{f.relative_to(ROOT)}: ja hi ha una pàgina amb l'adreça /{a['slug']}/")
        if a.get("image") and not (SRC / "img" / a["image"]).exists():
            errors.append(f"{f.relative_to(ROOT)}: no trobo la imatge src/img/{a['image']}")
        if a.get("photo"):
            check_photo(a["photo"], f"{f.relative_to(ROOT)} (photo)")
        a["date_text"] = data_llarga(a["date"], lang)
        first = next(b for b in a["body"] if isinstance(b, str))
        a["summary"] = a.get("summary") or (first if len(first) <= 230 else first[:230].rsplit(" ", 1)[0] + "…")
        a["words"] = sum(len(b.split()) for b in a["body"] if isinstance(b, str))
        articles.append(a)
    articles.sort(key=lambda a: a["date"], reverse=True)
    # El menú només pot portar a pàgines que existeixen (o a l'inici, "")
    for n in s.get("nav", []):
        for item in [n] + n.get("children", []):
            if item.get("slug") not in slugs | {""} and not item.get("href"):
                errors.append(f"data/{LANGS[lang]['prefix']}site.json (nav): «{item.get('title')}» porta a /{LANGS[lang]['prefix']}{item.get('slug')}/, però no hi ha la pàgina")
    LANG[lang] = {"site": s, "home": home, "pages": pages, "slugs": slugs, "articles": articles}

# Compatibilitat amb la resta del fitxer (adreces antigues): les pàgines en català
slugs = LANG["ca"]["slugs"]

# ---------- Edicions d'El Treball que Reconnecta (data/edicions.json) ----------
# {"edicions": [{"format": "taller|cicle|cap-de-setmana", "data_inici": "2027-01-12", "sessions": 4, "durada_per_sessio": "2 h",
#                "lloc": "…", "enllac": "(opcional) adreça d'inscripció pròpia"}]}
# Els preus no hi van: es llegeixen de la proposta (una sola font). Les edicions que ja han passat no es mostren.
EDICIONS_RAW = []
_ed = DATA / "edicions.json"
if _ed.exists():
    EDICIONS_RAW = json.loads(_ed.read_text(encoding="utf-8")).get("edicions", [])
for _i, _e in enumerate(EDICIONS_RAW, 1):
    for _k in ("format", "data_inici", "sessions", "durada_per_sessio", "lloc"):
        if not _e.get(_k):
            errors.append(f"data/edicions.json: l'edició {_i} no porta «{_k}»")
    if _e.get("format") not in TQR_FORMATS:
        errors.append(f"data/edicions.json: l'edició {_i} té un format desconegut ({_e.get('format')!r}); ha de ser {', '.join(TQR_FORMATS)}")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(_e.get("data_inici", ""))):
        errors.append(f"data/edicions.json: l'edició {_i} ha de portar la data com a AAAA-MM-DD (ara: {_e.get('data_inici')!r})")


def edicions_de(lang):
    """Les edicions que encara no han passat, per ordre de data, amb els textos de la llengua i els preus del seu format."""
    ui = LANG[lang]["site"].get("ui", {}).get("edicions", {})
    today = time.strftime("%Y-%m-%d")
    out = []
    for e in sorted(EDICIONS_RAW, key=lambda e: e.get("data_inici", "")):
        if e.get("data_inici", "") < today or e.get("format") not in TQR_FORMATS:
            continue
        k = e["format"]
        n = int(e["sessions"])
        fmt = ui.get("formats", {}).get(k, k)
        date_text = data_llarga(e["data_inici"], lang)
        rows = price_rows(TQR_SLUG, lang, "data/edicions.json")
        out.append({"format": k, "label": fmt, "iso": e["data_inici"], "date_text": date_text, "place": e["lloc"],
                    "sessions_text": (ui.get("sessions_one", "{n} × {d}") if n == 1 else ui.get("sessions", "{n} × {d}")).format(n=n, d=e["durada_per_sessio"]),
                    "price_rows": [{"values": rows[TQR_FORMATS.index(k)]["values"]}] if rows else [], "link": e.get("enllac", ""),
                    "value": f"{fmt} · {date_text}"})
    return out

if errors:
    print("No s'ha generat la web. Cal arreglar:", *("- " + e for e in errors), sep="\n")
    sys.exit(1)


def cap(s):
    """La primera lletra en majúscula, encara que davant hi hagi «¿», «¡» o cometes (p. ex. «¿qué nos mueve?»)."""
    if not s:
        return s
    out = re.sub(r"^([¿¡«“\"'(]*)(\w)", lambda m: m.group(1) + m.group(2).upper(), str(s), count=1)
    return Markup(out) if isinstance(s, Markup) else out


class TranslatedLoader(FileSystemLoader):
    """Plantilles d'una altra llengua: les mateixes de src/templates/, amb els textos canviats segons
    data/<llengua>/plantilles.json: {"base.html": [["text en català", "text traduït"], ...], ...}.
    Si un text en català ja no hi és (perquè s'ha canviat la plantilla), ho diu i no genera res."""

    def __init__(self, path, lang):
        super().__init__(path)
        f = LANGS[lang]["data"] / "plantilles.json"
        self.where = f.relative_to(ROOT)
        self.repl = {k: v for k, v in json.loads(f.read_text(encoding="utf-8")).items() if not k.startswith("_")} if f.exists() else {}
        self.used = set()

    def get_source(self, environment, template):
        src, filename, uptodate = super().get_source(environment, template)
        pairs = self.repl.get(template)
        if pairs:
            self.used.add(template)
            missing = [a for a, b in pairs if a not in src]
            if missing:
                raise SystemExit(f"No s'ha generat la web. A {self.where}, «{template}» té textos que ja no són a la plantilla:\n" + "\n".join("- " + m for m in missing))
            # Tots alhora i el més llarg primer, perquè un text traduït no es torni a traduir
            table = dict(pairs)
            rx = re.compile("|".join(re.escape(a) for a in sorted(table, key=len, reverse=True)))
            src = rx.sub(lambda m: table[m.group(0)], src)
        return src, filename, uptodate


img = SRC / "img"
ENVS = {}
for lang in LANGS:
    loader = FileSystemLoader(SRC / "templates") if lang == "ca" else TranslatedLoader(SRC / "templates", lang)
    env = Environment(loader=loader, autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)
    # |cap: la primera lletra en majúscula (els avantítols de WordPress anaven en minúscula perquè es pintaven en majúscules)
    env.filters["cap"] = cap
    env.globals["photo_info"] = photo_info
    env.globals.update(icon=icon, site=LANG[lang]["site"], edicions=edicions_de(lang), tqr_formats=TQR_FORMATS, noindex=NOINDEX, version=str(int(time.time())),
                       logo=(img / "logo-elara.png").exists(),
                       favicon=(img / "favicon-48.png").exists(),
                       partners_logo=(img / "lespiral-elara.png").exists(),
                       articles=LANG[lang]["articles"], lang=lang, locale=LANGS[lang]["locale"])
    ENVS[lang] = env

PAGES = []


def alternates(lang, slug):
    """Les adreces de la mateixa pàgina en cada llengua (per al selector i per a hreflang)."""
    ca = TO_CA[lang].get(slug, slug) if slug else ""
    out = []
    for l, L in LANGS.items():
        s = FROM_CA[l].get(ca)
        out.append({"lang": l, "short": L["short"], "name": L["name"], "current": l == lang,
                    "missing": s is None, "path": L["prefix"] + (s + "/" if s else "")})
    return out


def render(template, path, lang="ca", slug=None, **ctx):
    depth = len([p for p in path.split("/") if p])
    pre = len([p for p in LANGS[lang]["prefix"].split("/") if p])
    aroot = ctx.pop("aroot", "../" * depth)                  # fins a l'arrel de la web (assets/)
    root = ctx.pop("root", "../" * (depth - pre))            # fins a l'inici de la llengua (enllaços)
    canonical = None if path.endswith(".html") else SITE_URL + (path + "/" if path else "")
    if canonical and not (ctx.get("page") or {}).get("noindex"):
        PAGES.append(canonical)
    alts = alternates(lang, slug if slug is not None else "") if canonical and len(LANGS) > 1 else []
    for a in alts:
        a["url"] = SITE_URL + a["path"]
        a["href"] = aroot + a["path"]
    og = None
    if canonical:   # pàgines del sitemap: foto de capçalera / d'article, o la de la portada per defecte
        ph = (ctx.get("page") or {}).get("head_photo") or (ctx.get("h") or {}).get("head_photo") or (ctx.get("article") or {}).get("photo") or LANG[lang]["home"].get("head_photo")
        if ph:
            og = {"url": f"{SITE_URL}assets/img/og/{og_jpg(ph)}", "alt": ph["alt"]}
    out = ENVS[lang].get_template(template).render(root=root, aroot=aroot, canonical=canonical, alts=alts, og=og, **ctx)
    dest = OUT / path / "index.html" if not path.endswith(".html") else OUT / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(out, encoding="utf-8")
    return out


if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir()

pending = 0
for lang, L in LANG.items():
    pre = LANGS[lang]["prefix"]
    if L["home"].get("head_photo"):
        check_photo(L["home"]["head_photo"], f"data/{pre}site.json (home, head_photo)")
        REPLACED.add(f"escenes/arc-{L['home'].get('arc', 'hero')}.html")
    pending += len(PENDENT.findall(render("home.html", pre.rstrip("/"), lang, "", section="", h=L["home"])))
    for p in L["pages"]:
        pending += len(PENDENT.findall(render("page.html", pre + p["slug"], lang, p["slug"], section=p.get("section", p["slug"]), page_title=p["title"], page_description=p.get("description") or p.get("lead"), page=p)))
    art_section = next((p["slug"] for p in L["pages"] if any(s.get("type") == "articles" for s in p["sections"])), "articles")
    for a in L["articles"]:
        pending += len(PENDENT.findall(render("article.html", pre + a["slug"], lang, a["slug"], section=art_section, page_title=a["title"], page_description=a["summary"], article=a, articles_slug=art_section)))
    unused = set(ENVS[lang].loader.repl) - ENVS[lang].loader.used - REPLACED if lang != "ca" else set()
    if unused:
        errors.append(f"data/{pre}plantilles.json: aquestes plantilles no es fan servir enlloc: {', '.join(sorted(unused))}")
render("404.html", "404.html", page_title="Pàgina no trobada", root=BASE, aroot=BASE, base=BASE)
home = LANG["ca"]["home"]
pages = LANG["ca"]["pages"]
articles = LANG["ca"]["articles"]

# Adreces antigues de la web de WordPress que ja no són una pàgina: porten a la nova.
# A data/site.json, "redirects": {"adreça-antiga": "pagina/#seccio" o "https://..."}
REDIRECT = """<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="robots" content="noindex">
<title>{title}</title><link rel="canonical" href="{to}"><meta http-equiv="refresh" content="0; url={to}">
</head><body><p>{msg}: <a href="{to}">{to}</a></p></body></html>
"""
n_redirects = 0
for lang in LANGS:
    pre = LANGS[lang]["prefix"]
    lslugs = LANG[lang]["slugs"]
    for old, to in (LANG[lang]["site"].get("redirects") or {}).items():
        old = old.strip("/")
        where = f"data/{pre}site.json (redirects)"
        if old in lslugs:
            errors.append(f"{where}: /{pre}{old}/ és una pàgina de la web; no pot portar a una altra")
            continue
        if not to.startswith("http"):
            page = to.split("#")[0].split("?")[0].strip("/")
            if page and page not in lslugs:
                errors.append(f"{where}: /{pre}{old}/ porta a /{pre}{page}/, que no existeix")
                continue
            to = SITE_URL + pre + to.lstrip("/")
        dest = OUT / (pre + old) / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(REDIRECT.format(title=site["name"], to=to, lang=lang, msg="Esta página ha cambiado de dirección" if lang == "es" else "Aquesta pàgina ha canviat d'adreça"), encoding="utf-8")
        n_redirects += 1
# Una marca [PENDENT] vol dir que falta una dada o un enllaç: no es genera la web per publicar.
# Només es deixa passar per fer una previsualització local: PREVIEW=1 python3 build.py (i llavors NO es fa commit de docs/).
if pending and not os.environ.get("PREVIEW"):
    errors.append(f"hi ha {pending} marques [PENDENT] a la web generada (p. ex. un enllaç sense adreça): no es pot publicar fins que es resolguin. Per veure-ho en local: PREVIEW=1 python3 build.py (sense fer commit de docs/)")
if errors:
    print("No s'ha generat la web. Cal arreglar:", *("- " + e for e in errors), sep="\n")
    shutil.rmtree(OUT)
    sys.exit(1)

(OUT / "assets").mkdir(exist_ok=True)
shutil.copy(SRC / "site.css", OUT / "assets" / "site.css")
shutil.copy(SRC / "site.js", OUT / "assets" / "site.js")
if (SRC / "fonts").exists():
    shutil.copytree(SRC / "fonts", OUT / "assets" / "fonts")
if img.exists():
    shutil.copytree(img, OUT / "assets" / "img")
if (SRC / "descarregables").exists():
    shutil.copytree(SRC / "descarregables", OUT / "assets" / "descarregables")
if OG_FILES:
    (OUT / "assets" / "img" / "og").mkdir(parents=True, exist_ok=True)
    for _n, _b in OG_FILES.items():
        (OUT / "assets" / "img" / "og" / _n).write_bytes(_b)
(OUT / ".nojekyll").write_text("")
if NOINDEX:
    (OUT / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
else:
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}sitemap.xml\n")
    today = time.strftime("%Y-%m-%d")
    urls = "".join(f"  <url><loc>{u}</loc><lastmod>{today}</lastmod></url>\n" for u in PAGES)
    (OUT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n', encoding="utf-8")
if (ROOT / "CNAME").exists():
    shutil.copy(ROOT / "CNAME", OUT / "CNAME")

langs = ", ".join(f"{L['name'].lower()}: {len(LANG[l]['pages']) + 1} pàgines i {len(LANG[l]['articles'])} articles" for l, L in LANGS.items())
print(f"Fet: {langs}; {n_redirects} adreces antigues redirigides, {pending} marques [PENDENT]. adreça={SITE_URL} cercadors={'no' if NOINDEX else 'sí'}")
