"""Revisiones de un plano (A, B, C…): letra, fecha, descripción y autor.

Las tienen los ensamblajes y las planchas. La última es la revisión vigente:
sale en el cajetín de cada hoja junto con una tabla de las más recientes.
Funciona igual que ``configs``: ``init_state`` en el constructor, ``dump`` al
serializar y ``load`` al leer.
"""

from __future__ import annotations

import string
from dataclasses import dataclass
from datetime import date as _date

# filas de la tabla de revisiones que entran en el cajetín
TITLE_ROWS = 4


@dataclass
class Revision:
    rev: str
    date: str = ""
    description: str = ""
    author: str = ""

    def to_dict(self) -> dict:
        d = {"rev": self.rev, "date": self.date}
        if self.description:
            d["description"] = self.description
        if self.author:
            d["author"] = self.author
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Revision":
        return cls(rev=str(d.get("rev", "")), date=str(d.get("date", "")),
                   description=str(d.get("description", "")),
                   author=str(d.get("author", "")))


# ----- estado en el objeto -------------------------------------------
def init_state(obj) -> None:
    obj.revisions = []


def dump(obj, d: dict) -> dict:
    if getattr(obj, "revisions", None):
        d["revisions"] = [r.to_dict() for r in obj.revisions]
    return d


def load(obj, d: dict) -> None:
    obj.revisions = [Revision.from_dict(r) for r in d.get("revisions", [])
                     if isinstance(r, dict) and r.get("rev")]


# ----- letras ---------------------------------------------------------
def letter(n: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA… (como las columnas de una planilla).
    Se saltan I y O, que se confunden con 1 y 0 en un plano."""
    alphabet = [c for c in string.ascii_uppercase if c not in "IO"]
    out = ""
    n += 1
    while n:
        n, r = divmod(n - 1, len(alphabet))
        out = alphabet[r] + out
    return out


def next_rev(obj) -> str:
    used = {r.rev for r in getattr(obj, "revisions", [])}
    i = len(used)
    while letter(i) in used:
        i += 1
    return letter(i)


# ----- edición --------------------------------------------------------
def add_revision(obj, description: str = "", author: str = "",
                 when: str | None = None) -> Revision:
    rev = Revision(next_rev(obj), when or _date.today().isoformat(),
                   description, author)
    obj.revisions.append(rev)
    return rev


def remove_revision(obj, index: int) -> None:
    if 0 <= index < len(obj.revisions):
        del obj.revisions[index]


def current(obj) -> str:
    revs = getattr(obj, "revisions", None)
    return revs[-1].rev if revs else ""


def title_fields(obj) -> dict:
    """Campos del cajetín: revisión vigente y las últimas de la tabla."""
    revs = list(getattr(obj, "revisions", None) or [])
    return {"revision": current(obj),
            "revisions": [(r.rev, r.date, r.description)
                          for r in revs[-TITLE_ROWS:]]}
