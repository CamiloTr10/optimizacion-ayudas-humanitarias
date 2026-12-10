"""Lógica de negocio: orquesta el flujo Datos -> Validación -> Modelo -> Solver -> Interpretación."""
from __future__ import annotations

import constructor
import interpretador
import solver
import validador
from modelos import Escenario


class ErrorValidacion(ValueError):
    def __init__(self, errores: list[str]):
        super().__init__("\n".join(errores))
        self.errores = errores


def optimizar(esc: Escenario, tiempo_limite: float | None = 60, relajar: bool = False):
    """Devuelve (Resultado, Modelo). Lanza ErrorValidacion si los datos no son válidos.

    relajar=True resuelve la relajación lineal (sin integralidad), con la misma validación previa.
    """
    errores, avisos = validador.validar(esc)
    if errores:
        raise ErrorValidacion(errores)
    modelo = constructor.construir(esc, relajar=relajar)
    sol = solver.resolver(modelo, tiempo_limite)
    res = interpretador.interpretar(esc, modelo, sol)
    res.avisos = avisos
    return res, modelo
