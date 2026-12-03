# Mes séances – Atalante (application personnelle, non officielle)

Affiche le programme de https://atalante-cinema.org/films/ et permet, pour chaque séance,
d'ajouter un événement à l'agenda du téléphone avec deux rappels : la veille et 1 h avant.

- `scraper/scrape.py` lit le site et écrit `data/films.json` + un fichier `data/ics/*.ics` par séance.
- `.github/workflows/maj.yml` le lance toutes les 3 heures.
- Notification des nouveaux films (optionnel) : créer le secret `NTFY_TOPIC` du dépôt
  et s'abonner à ce même sujet dans l'application ntfy.
