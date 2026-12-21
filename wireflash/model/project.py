"""Proyecto: agrupa los ensamblajes, las planchas de Instalación, la vista
de Sistema y los ajustes del DRC, y lo guarda en una carpeta.

Vive aparte de ``harness`` porque reúne a todos los demás módulos del
modelo; así ninguno de ellos necesita importarlo.
"""

from __future__ import annotations

import itertools
import json
import os
import re

from .harness import ASSEMBLY_EXT, Harness
from .install import Panel
from .system import SystemDesign


def _safe_filename(name: str, used: set[str]) -> str:
    """Nombre de archivo seguro y único (sin extensión) para un ensamblaje."""
    base = re.sub(r"[^\w.-]+", "_", name.strip()) or "ensamblaje"
    cand = base
    n = 2
    while cand.lower() in used:
        cand = f"{base}_{n}"
        n += 1
    used.add(cand.lower())
    return cand


# ===================================================================
#  Proyecto: agrupa varios ensamblajes (cable assemblies)
# ===================================================================
class Project:
    """Un proyecto contiene varios ensamblajes (cada uno es un ``Harness``).

    Un mismo ensamblaje puede reutilizarse en otros proyectos a través de la
    librería de ensamblajes: al añadirlo se copia (deep copy) en el proyecto,
    de modo que editarlo en un proyecto no afecta a los demás.
    """

    def __init__(self, name: str = "Proyecto sin titulo") -> None:
        self.name = name
        self.author = ""           # para el cajetín del PDF
        self.version = ""          # para el cajetín del PDF
        self.logo = ""             # ruta a imagen para el cajetín genérico
        # campos generales (estilo KiCad "field name templates"): nombres de
        # campo que existen en TODOS los componentes del proyecto, vacíos por
        # defecto; el valor por instancia vive en ``comp.params[nombre]``
        self.field_templates: list[str] = []
        # variables de texto del usuario (${NOMBRE} en notas y cajetines)
        self.text_vars: dict[str, str] = {}
        self.assemblies: list[Harness] = []
        # planchas / cajas del modo Instalación (ver model/install.py)
        self.panels: list = []
        # DRC: severidades por regla y exclusiones (ver model/drc.py)
        self.drc_settings: dict = {"severities": {}, "exclusions": [],
                                   "comments": {}, "excluded_rules": {}}
        # vista de sistema: cajas, equipos y cables entre ellos
        self.system = SystemDesign()

    def add_assembly(self, h: Harness) -> Harness:
        self.assemblies.append(h)
        return h

    def remove_assembly(self, h: Harness) -> None:
        self.assemblies = [a for a in self.assemblies if a is not h]

    def unique_name(self, base: str = "Ensamblaje") -> str:
        existing = {a.name for a in self.assemblies}
        if base not in existing:
            return base
        for n in itertools.count(2):
            cand = f"{base} {n}"
            if cand not in existing:
                return cand

    def to_dict(self, slim: bool = False) -> dict:
        return {
            "kind": "project",
            "name": self.name,
            "author": self.author,
            "version": self.version,
            "logo": self.logo,
            "field_templates": list(self.field_templates),
            "text_vars": dict(self.text_vars),
            "assemblies": [h.to_dict(slim=slim) for h in self.assemblies],
            "panels": [pn.to_dict() for pn in self.panels],
            "drc": self.drc_settings,
            "system": self.system.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        # formato proyecto
        if d.get("kind") == "project" or "assemblies" in d:
            p = cls(d.get("name", "Proyecto"))
            p.author = d.get("author", "")
            p.version = d.get("version", "")
            p.logo = d.get("logo", "")
            p.field_templates = [str(x) for x in d.get("field_templates", [])
                                 if str(x).strip()]
            p.text_vars = {str(k): str(v) for k, v in
                           (d.get("text_vars") or {}).items() if str(k).strip()}
            p.assemblies = [Harness.from_dict(a) for a in d.get("assemblies", [])]
            p.panels = _load_panels(d)
            p.drc_settings = _load_drc(d)
            p.system = _load_system(d)
            if not p.assemblies:
                p.assemblies = [Harness("Ensamblaje 1")]
            return p
        # compatibilidad: un solo arnés -> proyecto con un ensamblaje
        h = Harness.from_dict(d)
        p = cls(h.name or "Proyecto")
        p.assemblies = [h]
        return p

    def save(self, path: str, slim: bool = True) -> None:
        # los ARCHIVOS van slim; la copia de recuperación usa to_dict() pleno
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(slim=slim), f, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    # ----- formato carpeta (estilo KiCad) ----------------------------
    def save_project(self, project_file: str) -> None:
        """Guarda el proyecto como una carpeta: un archivo de proyecto
        (PROJECT_EXT) que referencia un archivo por ensamblaje (ASSEMBLY_EXT)
        en la MISMA carpeta."""
        folder = os.path.dirname(os.path.abspath(project_file))
        os.makedirs(folder, exist_ok=True)
        # archivos que este proyecto tenía antes (para borrar los que sobren)
        old_refs = {h.filename for h in self.assemblies if h.filename}
        # y los que el archivo de proyecto anterior listaba (una hoja que se
        # juntó con otra ya no está entre los ensamblajes)
        try:
            with open(project_file, encoding="utf-8") as f:
                prev = json.load(f).get("assembly_files", [])
            old_refs |= {os.path.basename(r) for r in prev
                         if isinstance(r, str) and r.endswith(ASSEMBLY_EXT)}
        except (OSError, ValueError, AttributeError):
            pass
        used: set[str] = set()
        refs: list[str] = []
        for h in self.assemblies:
            # el nombre de archivo SIGUE al nombre del ensamblaje (si lo
            # renombras, el .wfasm se renombra al guardar)
            fname = _safe_filename(h.name, used) + ASSEMBLY_EXT
            h.filename = fname
            h.save(os.path.join(folder, fname))
            refs.append(fname)
        # borra los .wfasm que este proyecto ya no usa (p.ej. tras renombrar)
        for old in old_refs - set(refs):
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
        data = {
            "kind": "project",
            "name": self.name,
            "author": self.author,
            "version": self.version,
            "logo": self.logo,
            "field_templates": list(self.field_templates),
            "text_vars": dict(self.text_vars),
            "assembly_files": refs,
            "panels": [pn.to_dict() for pn in self.panels],
            "drc": self.drc_settings,
            "system": self.system.to_dict(),
        }
        with open(project_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @classmethod
    def load_project(cls, project_file: str) -> "Project":
        """Carga un proyecto-carpeta: lee el archivo de proyecto y cada
        ensamblaje referenciado desde la misma carpeta."""
        folder = os.path.dirname(os.path.abspath(project_file))
        with open(project_file, encoding="utf-8") as f:
            d = json.load(f)
        # archivos de ensamblaje externos -> formato carpeta
        if "assembly_files" in d:
            p = cls(d.get("name", "Proyecto"))
            p.author = d.get("author", "")
            p.version = d.get("version", "")
            p.logo = d.get("logo", "")
            p.field_templates = [str(x) for x in d.get("field_templates", [])
                                 if str(x).strip()]
            p.text_vars = {str(k): str(v) for k, v in
                           (d.get("text_vars") or {}).items() if str(k).strip()}
            p.panels = _load_panels(d)
            p.drc_settings = _load_drc(d)
            p.system = _load_system(d)
            p.assemblies = []
            for fname in d.get("assembly_files", []):
                h = Harness.load(os.path.join(folder, fname))
                h.filename = fname
                p.assemblies.append(h)
            if not p.assemblies:
                p.assemblies = [Harness("Ensamblaje 1")]
            return p
        # si no, es el formato antiguo (todo embebido)
        return cls.from_dict(d)


def _load_system(d: dict):
    return SystemDesign.from_dict(d.get("system"))


def _load_drc(d: dict) -> dict:
    raw = d.get("drc") if isinstance(d.get("drc"), dict) else {}
    sev = raw.get("severities") if isinstance(raw.get("severities"), dict) else {}
    exc = raw.get("exclusions") if isinstance(raw.get("exclusions"), list) else []
    com = raw.get("comments") if isinstance(raw.get("comments"), dict) else {}
    rules = (raw.get("excluded_rules")
             if isinstance(raw.get("excluded_rules"), dict) else {})
    return {"severities": {str(k): str(v) for k, v in sev.items()},
            "exclusions": [str(x) for x in exc],
            "comments": {str(k): str(v) for k, v in com.items()},
            "excluded_rules": {str(k): str(v) for k, v in rules.items()}}


def _load_panels(d: dict) -> list:
    return [Panel.from_dict(x) for x in d.get("panels", [])]
