#!/usr/bin/env python3
"""Retire des compteurs un passage déjà compté.

Un relevé défectueux ne se voit pas toujours le jour même. Celui du 10/11/2026
portait ~29 000 sujets de trop et donnait pour fermées les dates du 7 au
9 décembre : 19,3 % des places ouvertes la veille y passaient « fermées »,
puis rouvraient le lendemain. Les deux passages qui le touchent (09→10 et
10→11) avaient été comptés comme les autres.

Les compteurs sont additifs : un passage se retire donc exactement comme il
s'est ajouté. Ce script rejoue `compter` sur les deux états datés que la
réserve garde soixante jours (`gh release download etat`), avec le même code
que la collecte, puis soustrait le résultat de la tranche du mois.

L'axe et l'heure de départ ne sont pas dans les états : ils viennent du
référentiel, qui tient les attributs les plus récents de chaque service. Un
service décalé depuis peut donc tomber dans une autre case `pointe` que le jour
du comptage — mesuré sur le 10/11 : 13 cases de la table `horizon`, surtout des
trains de nuit. Ce qui dépasse d'une case est alors repris sur sa voisine de
même axe et même horizon : le total par (axe, horizon) reste exact, seule la
répartition pointe/creuse de ces quelques sujets est approchée. Les trois
autres tables ne dépendent pas de l'heure et se soustraient exactement. Si même
la voisine ne suffit pas, rien n'est écrit.

Usage :

    gh release download etat --pattern 'etat-2026-11-09.csv.gz' --pattern 'etat-2026-11-10.csv.gz'
    python3 retirer_passage.py etat-2026-11-09.csv.gz etat-2026-11-10.csv.gz --essai
    python3 retirer_passage.py etat-2026-11-09.csv.gz etat-2026-11-10.csv.gz
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date
from pathlib import Path

import collecte


def charger(chemin: Path) -> tuple[str, dict]:
    collecte.ETAT = chemin
    jour, etat = collecte.charger_etat()
    if jour is None:
        sys.exit(f"✗ {chemin} : en-tête #snapshot= absent")
    return jour, etat


def voisines(cle: tuple, table: dict) -> list[tuple]:
    """Les cases de même axe et même horizon, aux autres valeurs de `pointe`."""
    axe, horizon, _pointe = cle
    return [c for c in table if c[0] == axe and c[1] == horizon and c != cle]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("veille", type=Path, help="état daté du relevé de départ")
    ap.add_argument("jour", type=Path, help="état daté du relevé d'arrivée")
    ap.add_argument("--essai", action="store_true", help="calculer et afficher sans rien écrire")
    args = ap.parse_args()

    veille_jour, veille = charger(args.veille)
    jour, arrivee = charger(args.jour)
    if (date.fromisoformat(jour) - date.fromisoformat(veille_jour)).days != 1:
        sys.exit(f"✗ {veille_jour} → {jour} : pas un passage d'un jour, il n'a pas été compté")

    ref = collecte.charger_referentiel()
    snapshot = {}
    manquants = 0
    for cle, (dispo, *_reste) in arrivee.items():
        service = ref.get(cle[1:])
        if service is None:
            manquants += 1
            continue
        snapshot[cle] = (dispo, service["axe"], service["heure_depart"])
    if manquants:
        sys.exit(f"✗ {manquants} sujets sans service au référentiel : rejeu impossible à l'identique")

    # Une tranche qui n'existe pas se charge vide : `compter` rend alors la
    # seule contribution du passage, avec exactement les clés de la collecte.
    mois = jour[:7]
    contribution, _neuf, bilan = collecte.compter(
        snapshot, veille, date.fromisoformat(veille_jour), "__retrait__"
    )
    print(
        f"→ passage {veille_jour} → {jour} rejoué : {bilan['communs']} communs, "
        f"{bilan['ferme']} fermetures, {bilan['rouvre']} réouvertures, "
        f"{bilan['nouveaux']} nouveaux, {bilan['disparus']} disparus"
    )

    # Le journal dit ce qui avait été compté ce jour-là : le rejeu doit le
    # retrouver au sujet près, sinon on retirerait autre chose que ce passage.
    with collecte.JOURNAL.open(encoding="utf-8", newline="") as f:
        lignes = [l for l in csv.DictReader(f) if l["snapshot"] == jour and l["ferme"]]
    if not lignes:
        sys.exit(f"✗ aucun passage compté le {jour} au journal")
    attendu = lignes[0]
    for champ in ("communs", "ferme", "rouvre", "nouveaux", "disparus"):
        if int(attendu[champ]) != bilan[champ]:
            sys.exit(f"✗ {champ} : {bilan[champ]} au rejeu, {attendu[champ]} au journal")
    print("  conforme au journal")

    tranches = {}
    for nom, apport in contribution.items():
        table = collecte.charger_compteurs(nom, mois)
        reports = 0
        for cle, valeurs in apport.items():
            case = table.setdefault(cle, [0, 0, 0, 0])
            for i, v in enumerate(valeurs):
                pris = min(case[i], v)
                case[i] -= pris
                reste = v - pris
                if reste and nom == "horizon":
                    for voisine in voisines(cle, table):
                        pris = min(table[voisine][i], reste)
                        table[voisine][i] -= pris
                        reste -= pris
                        reports += pris
                if reste:
                    sys.exit(f"✗ {nom} {cle} : la case ne contient pas ce passage (champ {i}, {reste} de trop)")
        for cle in [c for c, v in table.items() if not any(v)]:
            del table[cle]
        tranches[nom] = table
        total = sum(v[0] + v[2] for v in apport.values())
        note = f", dont {reports} reportées sur la case pointe/creuse voisine" if reports else ""
        print(f"  {nom} : {len(apport)} cases touchées, {total} observations retirées{note}")

    if args.essai:
        print("→ essai : rien n'est écrit")
        return 0
    for nom, table in tranches.items():
        collecte.ecrire_compteurs(nom, mois, table)
    print(f"→ compteurs de {mois} réécrits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
