"""Estructuras de datos del escenario.

Los nombres de los campos son las mismas claves del JSON. Aquí no se valida nada:
eso lo hacen lector.py (formato) y validador.py (contenido).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TipoAyuda:
    nombre: str
    indivisible: bool = False
    peso_unitario: float = 1.0  # carga de una unidad (para despacho y rutas)
    importancia: float = 1.0    # prioridad diferenciada por tipo de ayuda


@dataclass
class Centro:
    nombre: str
    capacidad_despacho: float
    inventario: dict[str, float] = field(default_factory=dict)      # tipo -> unidades (falta = 0)
    reserva_minima: dict[str, float] = field(default_factory=dict)  # tipo -> unidades no despachables
    activo: bool = True


@dataclass
class Zona:
    nombre: str
    prioridad: str                 # clave de Escenario.prioridades
    demanda: dict[str, float] = field(default_factory=dict)         # tipo -> unidades (falta = 0)
    poblacion: int = 0             # informativo; no entra al modelo
    cobertura_minima: float = 0.0  # fracción [0,1] de cada demanda de la zona


@dataclass
class Ruta:
    origen: str   # nombre de centro
    destino: str  # nombre de zona
    costo: float  # por unidad enviada
    capacidad: float
    disponible: bool = True


@dataclass
class Escenario:
    prioridades: dict[str, float]  # nombre de prioridad -> peso
    tipos_ayuda: list[TipoAyuda]
    centros: list[Centro]
    zonas: list[Zona]
    rutas: list[Ruta]              # par (centro, zona) sin ruta listada = no existe ruta
    nombre: str = ""
    presupuesto_maximo: float | None = None

    @classmethod
    def desde_dict(cls, d: dict) -> "Escenario":
        return cls(
            nombre=d.get("nombre", ""),
            prioridades=d["prioridades"],
            tipos_ayuda=[TipoAyuda(**t) for t in d["tipos_ayuda"]],
            centros=[Centro(**c) for c in d["centros"]],
            zonas=[Zona(**z) for z in d["zonas"]],
            rutas=[Ruta(**r) for r in d["rutas"]],
            presupuesto_maximo=d.get("presupuesto_maximo"),
        )
