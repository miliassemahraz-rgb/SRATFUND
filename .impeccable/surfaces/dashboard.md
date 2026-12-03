# Surface : tableau de bord (eustrat/app)

Mode : Operate. Construction : code (pas de génération d'image ; l'écran se construit mieux qu'il ne se dessine).
Monde visuel : établi (maquette validée, eustrat/app/ui.py et .streamlit/config.toml) ; hérité, pas remplacé.

Tâche : lire la réponse à Q1, repérer les écarts, descendre jusqu'à la paire de citations d'un lien.
Contraintes : Streamlit ; français ; aucun chiffre sans source ; résultats provisoires signalés.

## Direction contract

THESIS : la première vue répond à Q1 : le discours face aux appels. Elle refuse la grille de cartes de
chiffres clés.

OWN-WORLD : papier froid, encre bleu-noir, rampe bleu Journal officiel pour l'intensité. Le serif est réservé aux
citations et à la phrase d'ouverture. Les verdicts portent leur nom en toutes lettres, sur un vert, un ocre ou un
violet désaturés. Filets fins, rayon de 4 px, aucune ombre.

STORY : l'utilisateur voit combien de priorités ont des appels et lesquelles n'en ont pas, ainsi que la part
d'appels orphelins comparée au témoin 2023. Il clique un croisement domaine × programme, puis une priorité, et
arrive aux paires de citations.

FIRST VIEWPORT : une phrase d'ouverture en serif, chiffres de Q1 inclus. Dessous, la matrice domaines (lignes) ×
programmes (colonnes) des appels déclinés, en pleine largeur. Un clic sur une cellule ouvre sous la matrice les
priorités de ce croisement. Pas de bouton principal : l'action est le clic sur la matrice.

FORM : registre de comptes croisé (matrice cliquable, puis fiche). Première des cinq structures envisagées
(registre croisé ; liste classée des écarts ; nuage discours/appels ; parcours par domaine ; fiche unique).
seed: none (unavailable)

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
