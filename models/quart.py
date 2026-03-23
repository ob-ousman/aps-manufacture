"""
Gestion des quarts de travail et du calendrier de production.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, date, timedelta, time
from enum import Enum
from typing import Optional


class TypeQuart(Enum):
    MATIN = "matin"       # 06h - 14h
    APREM = "aprem"       # 14h - 22h
    NUIT  = "nuit"        # 22h - 06h


# Définition fixe des quarts (heure_debut, heure_fin)
HORAIRES_QUARTS: dict[TypeQuart, tuple[time, time]] = {
    TypeQuart.MATIN: (time(6,  0), time(14, 0)),
    TypeQuart.APREM: (time(14, 0), time(22, 0)),
    TypeQuart.NUIT:  (time(22, 0), time(6,  0)),   # passe minuit
}


@dataclass
class Quart:
    """
    Représente un quart de travail concret sur une date donnée.
    Ex: Quart MATIN du 2026-03-06  →  2026-03-06 06:00 → 14:00
    """
    type_quart: TypeQuart
    date_quart: date

    # Calculés automatiquement
    debut: datetime = field(init=False)
    fin:   datetime = field(init=False)

    def __post_init__(self):
        h_debut, h_fin = HORAIRES_QUARTS[self.type_quart]
        self.debut = datetime.combine(self.date_quart, h_debut)
        if self.type_quart == TypeQuart.NUIT:
            # Le quart de nuit se termine le lendemain matin
            self.fin = datetime.combine(self.date_quart + timedelta(days=1), h_fin)
        else:
            self.fin = datetime.combine(self.date_quart, h_fin)

    @property
    def duree_minutes(self) -> int:
        return int((self.fin - self.debut).total_seconds() / 60)

    def contient(self, dt: datetime) -> bool:
        """Vérifie si un instant appartient à ce quart."""
        return self.debut <= dt < self.fin

    def __repr__(self) -> str:
        return (f"Quart({self.type_quart.value} | "
                f"{self.debut.strftime('%d/%m %H:%M')} → "
                f"{self.fin.strftime('%d/%m %H:%M')})")


@dataclass
class CalendrierProduction:
    """
    Génère et expose la liste des quarts sur une plage de dates.
    Permet de savoir quels quarts sont actifs pour une machine donnée.
    """
    date_debut: date
    date_fin:   date
    quarts_actifs: list[TypeQuart] = field(
        default_factory=lambda: list(TypeQuart)
    )

    def generer_quarts(self) -> list[Quart]:
        """Retourne tous les quarts dans la plage date_debut → date_fin."""
        quarts = []
        current = self.date_debut
        ordre = [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT]
        while current <= self.date_fin:
            for type_q in ordre:
                if type_q in self.quarts_actifs:
                    quarts.append(Quart(type_quart=type_q, date_quart=current))
            current += timedelta(days=1)
        return quarts

    def quart_pour_datetime(self, dt: datetime) -> Optional[Quart]:
        """Retourne le quart correspondant à un instant donné."""
        for quart in self.generer_quarts():
            if quart.contient(dt):
                return quart
        return None

    def prochain_debut_quart(self, dt: datetime) -> datetime:
        """
        Retourne le prochain début de quart après dt.
        Jamais de ValueError : étend le calendrier automatiquement si nécessaire.
        """
        for quart in self.generer_quarts():
            if quart.debut > dt:
                return quart.debut
        # Dépasse la fin du calendrier → prolongation automatique
        ordre = [TypeQuart.MATIN, TypeQuart.APREM, TypeQuart.NUIT]
        date_ext = self.date_fin + timedelta(days=1)
        for _ in range(365):
            for type_q in ordre:
                if type_q in self.quarts_actifs:
                    q = Quart(type_quart=type_q, date_quart=date_ext)
                    if q.debut > dt:
                        return q.debut
            date_ext += timedelta(days=1)
        return dt + timedelta(hours=8)  # fallback ultime