# Mission M2 — veille et suivi (stage de M2 recherche 2027-2028)

Site d'aide pour trouver un M2 de recherche et un labo d'accueil (janvier 2028).

## Ce que fait GitHub tout seul, chaque matin (même ordinateur éteint)
1. Cherche les articles des 30 derniers jours d'équipes françaises sur 5 thèmes, dans **PubMed** et **OpenAlex**.
2. Écrit pour chaque article une phrase et un petit résumé **en français** (Gemini, si le secret `GEMINI_API_KEY` existe).
3. Enregistre le tout dans `site/data/publications.json` et met le site à jour sur GitHub Pages.

## Ce qui ne quitte jamais le navigateur
Le suivi (étapes cochées, favoris, labos, relances), le profil et le CV sont gardés **uniquement dans le navigateur** de la personne qui utilise le site. Rien de tout ça n'est envoyé sur GitHub ni à une IA.

## Réglages (une seule fois)
- **Settings > Pages > Source = « GitHub Actions »**
- **Settings > Secrets and variables > Actions > New repository secret** : `GEMINI_API_KEY` (la même clé gratuite que pour la veille glaucome). Sans elle, pas de résumés en français, le reste marche.
- Pour lancer une collecte tout de suite : onglet **Actions > Veille quotidienne > Run workflow**.

## Fichiers
- `collecter.py` : la collecte (Python standard, rien à installer).
- `.github/workflows/veille.yml` : le programme quotidien de GitHub.
- `site/index.html` : le site. `site/data/publications.json` : les articles collectés.
- `tests/` : tests lancés avant chaque collecte.
