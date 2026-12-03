#!/usr/bin/env python3
"""Programme les rappels de séance sur ntfy.

L'application publie chaque choix (ajout / retrait) sur le sujet <NTFY_TOPIC>-choix.
ntfy.sh n'accepte pas de différer un message de plus de 3 jours : l'application programme
elle-même les rappels proches, et ce script (lancé toutes les 3 h) programme les autres
quand ils entrent dans la fenêtre des 3 jours. L'état est gardé dans .state/rappels.json
(cache GitHub Actions, jamais publié).
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

TOPIC = os.environ.get("NTFY_TOPIC")
STATE = Path(__file__).resolve().parent.parent / ".state" / "rappels.json"
FENETRE = 70 * 3600  # un peu moins que la limite de 3 jours de ntfy.sh


def lire_choix(since):
    url = f"https://ntfy.sh/{TOPIC}-choix/json?poll=1&since={since}"
    with urllib.request.urlopen(url, timeout=30) as r:
        lignes = r.read().decode().splitlines()
    msgs = [json.loads(x) for x in lignes if x.strip()]
    return [m for m in msgs if m.get("event") == "message"]


def programmer(r):
    q = urllib.parse.urlencode({
        "at": str(int(r["at"])), "title": r["titre"], "priority": "5",  # max : sonnerie insistante (alarme)
        "tags": "alarm_clock,movie_camera", **({"click": r["lien"]} if r.get("lien") else {}),
    })
    req = urllib.request.Request(f"https://ntfy.sh/{TOPIC}?{q}", data=r["msg"].encode(), method="POST")
    urllib.request.urlopen(req, timeout=30).read()


def main():
    if not TOPIC:
        print("Pas de NTFY_TOPIC : rappels ignorés.")
        return
    etat = {"dernier": "all", "rappels": {}}
    if STATE.exists():
        etat = json.loads(STATE.read_text())

    try:
        msgs = lire_choix(etat["dernier"])
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Lecture des choix impossible : {e}")
    for m in sorted(msgs, key=lambda m: m["time"]):
        etat["dernier"] = m["id"]
        try:
            c = json.loads(m.get("message", ""))
        except ValueError:
            continue
        if c.get("action") == "add":
            for r in c.get("rappels", []):
                # si l'appli l'a déjà programmé, ou si on le connaît déjà, on ne le renvoie pas
                ancien = etat["rappels"].get(r["cle"], {})
                r["envoye"] = bool(r.get("envoye") or ancien.get("envoye"))
                etat["rappels"][r["cle"]] = r
        elif c.get("action") == "remove":
            for cle in [k for k in etat["rappels"] if k.startswith(c.get("id", "?") + "|")]:
                etat["rappels"].pop(cle)

    now = time.time()
    n = 0
    for cle, r in list(etat["rappels"].items()):
        if r["at"] < now - 86400:
            etat["rappels"].pop(cle)  # vieux rappel : on fait le ménage
        elif not r.get("envoye") and now + 60 < r["at"] <= now + FENETRE:
            programmer(r)
            r["envoye"] = True
            n += 1
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(etat, ensure_ascii=False))
    print(f"{n} rappel(s) programmé(s), {len(etat['rappels'])} en mémoire.")


if __name__ == "__main__":
    main()
