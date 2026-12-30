#!/usr/bin/env python3
"""Imatges per compartir (og:image, 1200x630) a l'estil d'El Trabajo (docs 106 i 107, 30/12/2026).

Llegeix data/compartir.json (una entrada per pàgina: foto de src/img/fotos, focus horitzontal en %, i per a cada llengua
etiqueta, títol, línia de secció, alt i nom del fitxer) i escriu src/img/compartir/<fitxer> (JPG < 290 KB).
El build fa servir aquestes imatges; les pàgines que no hi surten (legals, el Prat) usen la de la portada.
Una imatge JA PUBLICADA que canvia ha de tenir un nom nou (p. ex. -v2): WhatsApp guarda l'antiga.
Ús: python3 -I tools/genera-og-compartir.py   (cal Playwright, /usr/bin/google-chrome i Pillow)
"""
import base64, html, io, json, re
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
FOTOS, FONTS, OUT = ROOT / "src" / "img" / "fotos", ROOT / "src" / "fonts", ROOT / "src" / "img" / "compartir"


def uri(data, mime):
    return f"data:{mime};base64," + base64.b64encode(data).decode()


def photo(stem, focus):
    f = max(FOTOS.glob(f"{stem}-*.webp"), key=lambda f: int(re.search(r"-(\d+)\.webp$", f.name)[1]))
    im = Image.open(f).convert("RGB"); W, H = im.size
    w = round(H * 610 / 630); x = min(max(round(focus / 100 * W - w / 2), 0), W - w)
    b = io.BytesIO(); im.crop((x, 0, x + w, H)).resize((610, 630), Image.LANCZOS).save(b, "JPEG", quality=92)
    return uri(b.getvalue(), "image/jpeg")


faces = "".join(f"@font-face{{font-family:{n};src:url({uri((FONTS / f).read_bytes(), 'font/woff')});font-weight:{w}}}"
                for n, f, w in [("M", "montserrat-800.woff", 800), ("M", "montserrat-700.woff", 700), ("L", "lato-700.woff", 700)])
logo = uri((ROOT / "src" / "img" / "simbol-elara.png").read_bytes(), "image/png")
OUT.mkdir(exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    pg = b.new_page(viewport={"width": 1200, "height": 630})
    for e in json.loads((ROOT / "data" / "compartir.json").read_text(encoding="utf-8")):
        ph = photo(e["foto"], e["focus"])
        for lang in ("ca", "es"):
            t = e[lang]; n = len(t["titol"]); fs = 50 if n < 40 else 42 if n < 60 else 36
            pg.set_content(f"""<meta charset=utf-8><style>{faces}
body{{margin:0;width:1200px;height:630px;background:#01315b;position:relative;overflow:hidden}}
.ph{{position:absolute;right:0;top:0;width:610px;height:630px;background:url({ph}) center/cover}}
.t{{position:absolute;left:52px;top:56px;width:500px;color:#fff}}
.k{{font:700 19px/1.4 M;letter-spacing:.06em;color:#b9d4ad;text-transform:uppercase}}
.bar{{width:72px;height:5px;background:#b9d4ad;margin:24px 0 32px}}
h1{{font:800 {fs}px/1.16 M;margin:0;letter-spacing:-.01em}}
.b{{position:absolute;left:52px;bottom:44px;display:flex;align-items:center;gap:18px;color:#fff}}
.b img{{width:54px;height:54px;border-radius:50%;background:#fff;padding:9px;box-sizing:border-box}}
.b b{{font:700 23px/1.2 M;display:block}}.b span{{font:700 18px/1.4 L;color:#b9d4ad}}</style>
<div class=ph></div><div class=t><div class=k>{html.escape(t['etiqueta'])}</div><div class=bar></div><h1>{html.escape(t['titol'])}</h1></div>
<div class=b><img src="{logo}"><div><b>Elara Social</b><span>{html.escape(t['seccio'])}</span></div></div>""")
            pg.evaluate("document.fonts.ready"); pg.wait_for_timeout(400)
            k, title = pg.evaluate("[document.querySelector('.k').offsetHeight, document.querySelector('.t').getBoundingClientRect().bottom]")
            if k > 30 or title > 500:
                print("REVISA", t["fitxer"], k, title)
            im = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
            for q in (88, 84, 80, 76, 72):
                im.save(OUT / t["fitxer"], "JPEG", quality=q, optimize=True, progressive=True)
                if (OUT / t["fitxer"]).stat().st_size < 290_000:
                    break
    b.close()
