#!/usr/bin/env python3
"""Lit https://atalante-cinema.org/films/ et chaque fiche film, écrit data/films.json.

Bibliothèque standard uniquement (tourne tel quel dans GitHub Actions).
"""
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = "https://atalante-cinema.org"
UA = "Mozilla/5.0 (compatible; seances-perso/1.0)"
OUT = Path(__file__).resolve().parent.parent / "data" / "films.json"

MOIS = {m: i + 1 for i, m in enumerate(
    "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split())}

CATEGORIES = [
    ("a-laffiche", "À l'affiche", "/classification/a-laffiche/"),
    ("prochainement", "Prochainement", "/classification/prochainement/"),
    ("retour-de-cannes", "Retour de Cannes", "/type-public/retour-de-cannes/"),
    ("euskal-zinema-korner", "Euskal Zinema Korner", "/type-public/euskal-zinema-korner/"),
    ("jeune-public", "Jeune public", "/type-public/jeune-public/"),
    ("leffet-retro", "L'effet Rétro", "/type-public/leffet-retro/"),
]


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            print(f"  nouvel essai {url}: {e}", file=sys.stderr)
            time.sleep(3)


def text(fragment):
    """HTML -> texte simple, paragraphes séparés par une ligne vide."""
    if not fragment:
        return ""
    s = re.sub(r"<(script|style)\b.*?</\1>", "", fragment, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p\s*>", "\n\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def div_content(h, cls):
    """Contenu du premier <div class="cls"> (gère les div imbriqués)."""
    m = re.search(r'<div[^>]*class=["\']' + re.escape(cls) + r'["\'][^>]*>', h)
    if not m:
        return None
    pos, depth = m.end(), 1
    for t in re.finditer(r"<(/?)div\b[^>]*>", h[pos:]):
        depth += -1 if t.group(1) else 1
        if depth == 0:
            return h[pos:pos + t.start()]
    return h[pos:]


def film_links(h):
    return list(dict.fromkeys(re.findall(r'href="(https://atalante-cinema\.org/film/[^"/]+/)"', h)))


def slug_of(url):
    return url.rstrip("/").rsplit("/", 1)[-1]


def best_src(img_tag):
    srcset = re.search(r'srcset="([^"]+)"', img_tag or "")
    if srcset:
        cands = []
        for part in srcset.group(1).split(","):
            bits = part.strip().split()
            if len(bits) == 2 and bits[1].endswith("w"):
                cands.append((int(bits[1][:-1]), bits[0]))
        # ~433-480px de large : net sur téléphone sans être lourd
        cands.sort()
        for w, u in cands:
            if w >= 400:
                return u
        if cands:
            return cands[-1][1]
    m = re.search(r'src="([^"]+)"', img_tag or "")
    return m.group(1) if m else None


def parse_trailer(fragment):
    m = re.search(r"playTrailer\('([^']+)'", fragment or "")
    if not m:
        return None
    url = m.group(1)
    yt = re.search(r"youtube\.com/embed/([\w-]+)", url)
    if yt:
        return {"type": "youtube", "id": yt.group(1)}
    return {"type": "mp4", "url": url.split("?")[0]}


def infer_year(day, month, today):
    """Les dates du site n'ont pas d'année : on prend l'occurrence la plus proche."""
    best = None
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((d - today).days) < abs((best - today).days):
            best = d
    return best


def parse_film(url, today):
    h = get(url)
    main = h[h.find("<main"):] if "<main" in h else h
    f = {"slug": slug_of(url), "url": url}

    m = re.search(r'<h1 class="entry-title">\s*(.*?)\s*</h1>', main, re.S)
    f["titreFiche"] = text(m.group(1)) if m else ""
    for key, cls in [("pays", "pays"), ("annee", "annee"), ("duree", "duree")]:
        m = re.search(r'class="' + cls + r'">(.*?)</', main, re.S)
        f[key] = text(m.group(1)) if m else ""
    m = re.search(r'class="realisateur">(.*?)</div>', main, re.S)
    f["realisateur"] = re.sub(r"^Réalisé par\s*", "", text(m.group(1))) if m else ""
    m = re.search(r'class="acteurs">(.*?)</div>', main, re.S)
    f["acteurs"] = re.sub(r"^avec\s*", "", text(m.group(1))) if m else ""
    f["distinctions"] = text(div_content(main, "distinctions"))
    f["synopsis"] = text(div_content(main, "synopsis"))
    f["avis"] = text(div_content(main, "avis-atalante"))

    aff = div_content(main, "affiche-film")
    f["affiche"] = best_src(re.search(r"<img[^>]+>", aff).group(0)) if aff and "<img" in aff else None
    img = div_content(main, "image-fiche-film")
    m = re.search(r'<img[^>]+src="([^"]+)"', img or "")
    f["image"] = m.group(1) if m else None

    vid = re.search(r'<video.*?<source src="([^"]+)"', main, re.S)
    yt = re.search(r'youtube(?:-nocookie)?\.com/embed/([\w-]+)', div_content(main, "colonne-centrale") or "")
    if vid:
        f["bandeAnnonce"] = {"type": "mp4", "url": vid.group(1).split("?")[0]}
    elif yt:
        f["bandeAnnonce"] = {"type": "youtube", "id": yt.group(1)}
    else:
        f["bandeAnnonce"] = None

    # Événements liés (ciné-bébé, débat, avant-première...)
    evenements = []
    for ev_m in re.finditer(r'<div class="evenement-film">', main):
        ev = div_content(main[ev_m.start():], "evenement-film") or ""
        hl = re.search(r'class="headline">(.*?)</div>', ev, re.S)
        cm = re.search(r'class="comment">(.*?)</div>', ev, re.S)
        dt = re.search(r'class="date-evenement">(.*?)<div', ev, re.S)
        hr = re.search(r'class="heure-evenement">(.*?)</div>', ev, re.S)
        rv = re.search(r'<a[^>]*class="reserver"[^>]*href="([^"]+)"', ev) or \
            re.search(r'<a[^>]*href="([^"]+)"[^>]*class="reserver"', ev)
        evenements.append({
            "titre": text(hl.group(1)) if hl else "",
            "texte": text(cm.group(1)) if cm else "",
            "quand": " ".join(x for x in [text(dt.group(1)) if dt else "", text(hr.group(1)) if hr else ""] if x),
            "billetterie": html.unescape(rv.group(1)) if rv else None,
        })
    f["evenements"] = evenements
    ev_par_lien = {e["billetterie"]: e["titre"] for e in evenements if e["billetterie"]}

    seances = []
    for jour in re.finditer(r'<div class="ligne-jour row">(.*?)<!-- ligne-jour -->', main, re.S):
        bloc = jour.group(1)
        dm = re.search(r'class="date-seances[^"]*">\s*<div>(.*?)</div>', bloc, re.S)
        if not dm:
            continue
        dtxt = re.sub(r"\s+", " ", text(dm.group(1)))
        dd = re.search(r"(\d{1,2})\s+([a-zéû]+)(?:\s+(\d{4}))?", dtxt.lower())
        if not dd or dd.group(2) not in MOIS:
            continue
        day, month = int(dd.group(1)), MOIS[dd.group(2)]
        d = date(int(dd.group(3)), month, day) if dd.group(3) else infer_year(day, month, today)
        for s in re.finditer(r"<div\s+class='lien-container([^']*)'>(.*?)</div>", bloc, re.S):
            inner = s.group(2)
            a = re.search(r'<a[^>]*href="([^"]*)"[^>]*>\s*(\d{1,2})[:hH](\d{2})\s*</a>', inner, re.S)
            if not a:
                t = re.search(r"(\d{1,2})[:hH](\d{2})", text(inner))
                if not t:
                    continue
                hh, mm, billet = t.group(1), t.group(2), None
            else:
                billet, hh, mm = html.unescape(a.group(1)), a.group(2), a.group(3)
            sup = re.findall(r"<sup[^>]*>(.*?)</sup>", inner, re.S)
            extra = text(re.sub(r"<a\b.*?</a>|<sup.*?</sup>", "", inner, flags=re.S))
            seances.append({
                "date": d.isoformat(),
                "heure": f"{int(hh):02d}:{mm}",
                "version": " ".join(text(x) for x in sup if text(x)),
                "info": extra,
                "evenement": ev_par_lien.get(billet) if billet else None,
                "billetterie": billet or None,
                "passee": "passee" in s.group(1),
            })
    seances.sort(key=lambda x: (x["date"], x["heure"]))
    f["seances"] = seances
    return f


def parse_list(h):
    """Cartes de la page /films/ : titre, réalisateur, affiche, bande-annonce, section."""
    cards = {}
    sections = re.split(r"<h2>", h)
    for sec in sections[1:]:
        titre_sec = text(sec.split("</h2>", 1)[0])
        for card in re.split(r'<div class="wrapper-lien-film">', sec)[1:]:
            lm = re.search(r'href="(https://atalante-cinema\.org/film/[^"]+)"', card)
            if not lm:
                continue
            slug = slug_of(lm.group(1))
            if slug in cards:
                continue
            tm = re.search(r'class="titre-film">(.*?)</div>', card, re.S)
            rm = re.search(r'class="realisation-film">(.*?)</div>', card, re.S)
            im = re.search(r"<img[^>]+wp-post-image[^>]*>", card)
            cards[slug] = {
                "url": lm.group(1),
                "titre": text(tm.group(1)) if tm else slug,
                "de": re.sub(r"^de\s+", "", text(rm.group(1))) if rm else "",
                "afficheListe": best_src(im.group(0)) if im else None,
                "bandeAnnonceListe": parse_trailer(card),
                "section": titre_sec,
            }
    return cards


PARIS = ZoneInfo("Europe/Paris")
ADRESSE = "Cinéma l'Atalante, 3-5 quai Amiral Antoine Sala, 64100 Bayonne"
ICS_DIR = OUT.parent / "ics"


def minutes(duree):
    m = re.match(r"(\d+)\s*h\s*(\d*)", duree or "")
    return int(m.group(1)) * 60 + int(m.group(2) or 0) if m else 120


def ics_escape(s):
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics_fold(line):
    out, b = [], line.encode()
    while len(b) > 74:
        cut = 74
        while (b[cut] & 0xC0) == 0x80:  # ne pas couper un caractère UTF-8
            cut -= 1
        out.append(b[:cut].decode())
        b = b" " + b[cut:]
    out.append(b.decode())
    return "\r\n".join(out)


def seance_id(f, s):
    return f"{f['slug']}-{s['date']}-{s['heure'].replace(':', '')}"


def write_ics(f, s):
    """Un événement d'agenda avec deux alarmes : la veille (24 h avant) et 1 h avant."""
    start = datetime.fromisoformat(f"{s['date']}T{s['heure']}").replace(tzinfo=PARIS)
    end = start + timedelta(minutes=minutes(f.get("duree")))
    utc = lambda d: d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")  # noqa: E731
    titre = f["titre"] + (f" ({s['version']})" if s["version"] else "")
    desc = [f["titre"]]
    if f.get("realisateur"):
        desc.append("de " + f["realisateur"])
    if s.get("evenement"):
        desc.append(s["evenement"])
    if s.get("billetterie"):
        desc.append("Billetterie : " + s["billetterie"])
    desc.append(f["url"])
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//seances-perso//FR", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", "BEGIN:VEVENT",
        f"UID:{seance_id(f, s)}@seances-atalante",
        f"DTSTAMP:{utc(start)}", f"DTSTART:{utc(start)}", f"DTEND:{utc(end)}",
        "SUMMARY:" + ics_escape("🎬 " + titre),
        "LOCATION:" + ics_escape(ADRESSE),
        "DESCRIPTION:" + ics_escape("\n".join(desc)),
        "URL:" + (s.get("billetterie") or f["url"]),
        "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:" + ics_escape("Demain : " + titre + " à " + s["heure"]),
        "TRIGGER:-P1D", "END:VALARM",
        "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:" + ics_escape("Dans 1 h : " + titre),
        "TRIGGER:-PT1H", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR",
    ]
    (ICS_DIR / f"{seance_id(f, s)}.ics").write_text("\r\n".join(ics_fold(x) for x in lines) + "\r\n")


def notifier_nouveaux(nouveaux):
    """Notification téléphone via ntfy.sh, seulement si le secret NTFY_TOPIC est défini."""
    topic = os.environ.get("NTFY_TOPIC")
    if not topic or not nouveaux:
        return
    corps = "\n".join(f"• {f['titre']}" + (f" — de {f['realisateur']}" if f.get("realisateur") else "") for f in nouveaux)
    titre = "Nouveau film à l'Atalante" if len(nouveaux) == 1 else f"{len(nouveaux)} nouveaux films à l'Atalante"
    req = urllib.request.Request(
        "https://ntfy.sh/" + topic, data=corps.encode(), method="POST",
        headers={"Title": titre, "Tags": "movie_camera",
                 "Click": os.environ.get("APP_URL", "")})
    try:
        urllib.request.urlopen(req, timeout=20).read()
        print(f"Notification envoyée ({len(nouveaux)} nouveau(x)).")
    except Exception as e:  # noqa: BLE001
        print(f"  notification impossible: {e}", file=sys.stderr)


def main():
    today = date.today()
    liste_html = get(BASE + "/films/")
    cards = parse_list(liste_html)
    print(f"{len(cards)} films sur /films/")

    cats = {}
    for key, label, path in CATEGORIES:
        try:
            for u in film_links(get(BASE + path)):
                cats.setdefault(slug_of(u), []).append(key)
        except Exception as e:  # noqa: BLE001
            print(f"  catégorie {key} illisible: {e}", file=sys.stderr)

    # anciennes données : pour conserver la date de première apparition
    old = {}
    if OUT.exists():
        try:
            old = {f["slug"]: f for f in json.loads(OUT.read_text())["films"]}
        except Exception:  # noqa: BLE001
            old = {}

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    films = []
    for slug, c in cards.items():
        try:
            f = parse_film(c["url"], today)
        except Exception as e:  # noqa: BLE001
            print(f"  fiche {slug} illisible: {e}", file=sys.stderr)
            if slug in old:
                films.append(old[slug])
            continue
        f["titre"] = c["titre"]
        f["realisateur"] = f["realisateur"] or c["de"]
        f["affiche"] = f["affiche"] or c["afficheListe"]
        f["bandeAnnonce"] = f["bandeAnnonce"] or c["bandeAnnonceListe"]
        f["section"] = c["section"]
        f["categories"] = cats.get(slug, [])
        f["ajoute"] = old.get(slug, {}).get("ajoute", now)
        films.append(f)
        time.sleep(0.4)  # politesse envers le serveur

    if len(films) < 3:
        sys.exit("Trop peu de films lus : le site a peut-être changé, on ne remplace pas les données.")

    data = {
        "source": BASE + "/films/",
        "misAJour": now,
        "categories": [{"id": k, "nom": n} for k, n, _ in CATEGORIES],
        "films": films,
    }

    # fichiers agenda, régénérés à chaque passage (contenu déterministe)
    shutil.rmtree(ICS_DIR, ignore_errors=True)
    ICS_DIR.mkdir(parents=True)
    for f in films:
        for s in f["seances"]:
            s["id"] = seance_id(f, s)
            write_ics(f, s)

    # nouveaux films (pas lors de la toute première exécution)
    if old:
        notifier_nouveaux([f for f in films if f["slug"] not in old])

    new_json = json.dumps(data, ensure_ascii=False, indent=1)
    # n'écrit que si le contenu (hors horodatage) a changé, pour éviter des commits inutiles
    if OUT.exists():
        try:
            prev = json.loads(OUT.read_text())
            prev["misAJour"] = now
            if json.dumps(prev, ensure_ascii=False, indent=1) == new_json:
                print("Aucun changement.")
                return
        except Exception:  # noqa: BLE001
            pass
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(new_json)
    nb = sum(len(f["seances"]) for f in films)
    print(f"Écrit {OUT} : {len(films)} films, {nb} séances.")

if __name__ == "__main__":
    main()
