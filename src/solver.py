"""Ejecución del solver (CBC vía PuLP) en dos fases jerárquicas.

Fase 1: max cobertura ponderada C  ->  fija cuánto recibe cada par (zona, ayuda): y*.
Fase 2: min costo de transporte sujeto a Σ_c x[c,z,k] ≥ y*[z,k] para cada par (más las restricciones originales).
La fase 2 solo se acepta si, verificada fuera de CBC, cumple todas las restricciones, no reduce lo atendido
en ningún par más de TOL_VERIF·demanda y no cuesta más que la fase 1; si no, se conserva la fase 1.
"""
from __future__ import annotations

import os
import re
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field

import pulp

from constructor import Modelo

ESTADOS = {"Optimal": "Óptima", "Infeasible": "Infactible", "Unbounded": "No acotada",
           "Not Solved": "No resuelta", "Undefined": "Indefinida"}
CON_SOLUCION = ("Óptima", "Factible (límite de tiempo)")
TOLERANCIA = 1e-4    # brecha relativa de optimalidad de CBC (0.01 %); ver informe, sección 15
GAP_COSTO = 1e-3     # brecha relativa en la fase 2 (costo, 0.1 %): con 1e-4 la grande tarda >60 s
TOL_VERIF = 1e-7     # margen de error permitido al revisar nosotros mismos la solución de CBC
INVALIDA = "Inválida (error numérico)"


@dataclass
class Solucion:
    estado: str
    valor_objetivo: float | None   # C: cobertura ponderada en [0,1] de la solución final
    tiempo: float                  # segundos de reloj de ambas fases (incluye arrancar CBC)
    n_variables: int
    n_enteras: int
    n_restricciones: int           # de la fase 1 (la fase 2 agrega una)
    valores: dict = field(default_factory=dict)   # (centro, zona, tipo) -> valor sin redondear
    mensaje: str = ""
    tiempo_fases: tuple = (0.0, 0.0)
    nodos: tuple = (None, None)    # nodos de Branch and Bound enumerados por CBC en cada fase


def _ejecutar(prob, tiempo_limite, tolerancia):
    """Resuelve con CBC; devuelve (estado, segundos, nodos enumerados según el registro de CBC)."""
    fd, log = tempfile.mkstemp(suffix=".log")
    os.close(fd)
    try:
        t0 = time.perf_counter()
        status = prob.solve(pulp.PULP_CBC_CMD(msg=False, timeLimit=tiempo_limite, gapRel=tolerancia,
                                              logPath=log))
        segundos = time.perf_counter() - t0
        with open(log, encoding="utf-8", errors="replace") as f:
            m = re.search(r"Enumerated nodes:\s*(\d+)", f.read())
    finally:
        os.remove(log)
    estado = ESTADOS.get(pulp.LpStatus[status], pulp.LpStatus[status])
    if prob.sol_status == pulp.LpSolutionIntegerFeasible:
        estado = "Factible (límite de tiempo)"
    return estado, segundos, int(m.group(1)) if m else None


def verificar(modelo: Modelo, valores: dict, tol: float = TOL_VERIF) -> list[str]:
    """Restricciones del modelo que `valores` viola, evaluadas fuera de CBC.

    Las variables enteras se evalúan redondeadas (así se publican). Una restricción con solo variables
    enteras y coeficientes enteros se exige sin holgura; las demás, con tol·max(1, magnitud de sus términos).
    """
    val = {v.name: (round(valores.get(k, 0.0)) if v.cat == pulp.LpInteger else valores.get(k, 0.0))
           for k, v in modelo.x.items()}
    violadas = []
    for nombre, r in modelo.problema.constraints.items():
        terminos = [a * val[v.name] for v, a in r.items()]
        lhs = sum(terminos) + r.constant  # la restricción es: lhs (≤, ≥, =) 0
        exacta = float(r.constant).is_integer() and all(v.cat == pulp.LpInteger and float(a).is_integer()
                                                         for v, a in r.items())
        holgura = 0.0 if exacta else tol * max(1.0, abs(r.constant), sum(map(abs, terminos)))
        exceso = {pulp.LpConstraintLE: lhs, pulp.LpConstraintGE: -lhs}.get(r.sense, abs(lhs))
        if exceso > holgura:
            violadas.append(f"{nombre} (exceso {exceso:.3g})")
    if any(q < -tol * max(1.0, abs(q)) for q in val.values()):
        violadas.append("no negatividad")
    return violadas


def resolver(modelo: Modelo, tiempo_limite: float | None = 60, tolerancia: float = TOLERANCIA,
             lexicografico: bool = True) -> Solucion:
    prob = modelo.problema
    nv = len(modelo.x)
    ne = sum(v.cat == pulp.LpInteger for v in modelo.x.values())
    nr = len(prob.constraints)
    if modelo.conflictos:
        return Solucion("Infactible", None, 0.0, nv, ne, nr, mensaje="\n".join(modelo.conflictos))
    if not modelo.x:
        return Solucion("Óptima", 0.0, 0.0, 0, 0, nr,
                        mensaje="No hay variables: ninguna ruta utilizable conecta inventario con demanda. Cobertura 0 %.")

    estado, t1, n1 = _ejecutar(prob, tiempo_limite, tolerancia)
    if estado not in CON_SOLUCION:
        msg = ("El modelo no tiene solución factible. Con solo las restricciones obligatorias, no enviar nada "
               "siempre es factible; la causa está en las restricciones adicionales: cobertura mínima de zonas "
               "y/o presupuesto máximo de transporte.") if estado == "Infactible" else f"El solver terminó con estado: {estado}."
        return Solucion(estado, None, t1, nv, ne, nr, mensaje=msg, tiempo_fases=(t1, 0.0), nodos=(n1, None))

    valores = {k: (v.varValue or 0.0) for k, v in modelo.x.items()}
    violadas = verificar(modelo, valores)
    if violadas:
        return Solucion(INVALIDA, None, t1, nv, ne, nr, mensaje=(
            f"CBC devolvió una solución que, verificada fuera del solver, viola {len(violadas)} restricción(es): "
            + ", ".join(violadas[:5]) + ". Suele deberse a magnitudes extremas (cantidades muy grandes o muy "
            "pequeñas); exprese las cantidades en otra unidad. No se publica el plan."),
            tiempo_fases=(t1, 0.0), nodos=(n1, None))
    msg = "Fase 1 (cobertura): " + (f"óptima con brecha ≤ {tolerancia:.2%}" if estado == "Óptima" else
                                    "límite de tiempo; factible, sin optimalidad probada")
    t2, n2 = 0.0, None
    hay_costo = any(coef != 0 for coef in modelo.costo.values())
    if lexicografico and hay_costo:
        p2 = prob.copy()  # comparte variables y restricciones; cambia el objetivo y agrega los pisos y*
        p2.sense = pulp.LpMinimize
        p2.setObjective(modelo.costo)
        por_par = defaultdict(list)
        for (c, z, k), v in modelo.x.items():
            por_par[z, k].append((c, v))
        for i, ((z, k), vs) in enumerate(por_par.items()):
            y = sum(valores[c, z, k] for c, _ in vs)
            entero = vs[0][1].cat == pulp.LpInteger  # todas las variables de un par comparten el tipo de ayuda
            piso = round(y) if entero else y * (1 - 1e-9)  # 1e-9: evita infactibilidad por redondeo binario
            if piso > 0:
                # Normalizado por la demanda: la tolerancia absoluta de CBC queda relativa a d (demandas diminutas)
                d = modelo.demanda[z, k]
                p2 += pulp.lpSum(v for _, v in vs) * (1 / d) >= piso / d, f"fase2_atendido_{i}"
        estado2, t2, n2 = _ejecutar(p2, tiempo_limite, GAP_COSTO)
        if estado2 in CON_SOLUCION:
            v2 = {k: (v.varValue or 0.0) for k, v in modelo.x.items()}
            motivo = _rechazo_fase2(modelo, por_par, valores, v2)
            if motivo:
                msg += f". Fase 2 (costo): se descarta su solución ({motivo}); se conserva la de la fase 1"
            else:
                valores = v2
                msg += (f". Fase 2 (costo): mínimo con brecha ≤ {GAP_COSTO:.1%} manteniendo lo atendido en cada par "
                        "(zona, ayuda)" if estado2 == "Óptima" else
                        ". Fase 2 (costo): límite de tiempo; se usa el plan más barato hallado, sin brecha demostrada")
        else:
            msg += f". Fase 2 (costo): terminó con estado «{estado2}»; se conserva la solución de la fase 1 (costo sin optimizar)"
        for k, v in modelo.x.items():  # el modelo devuelto refleja la solución publicada
            v.varValue = valores[k]
    C = sum(modelo.cobertura.get(v, 0) * valores[k] for k, v in modelo.x.items()) / modelo.escala
    return Solucion(estado, C, t1 + t2, nv, ne, nr, valores, msg + ".", (t1, t2), (n1, n2))


def _rechazo_fase2(modelo: Modelo, por_par: dict, v1: dict, v2: dict) -> str:
    """Motivo para descartar la solución de la fase 2, o "" si conserva lo atendido y no encarece el plan.

    El estado de CBC no basta: con demandas diminutas o magnitudes grandes los pisos pueden quedar dentro
    de su tolerancia absoluta y perderse cobertura real.
    """
    for (z, k), vs in por_par.items():
        y1 = sum(v1[c, z, k] for c, _ in vs)
        y2 = sum(v2[c, z, k] for c, _ in vs)
        if y2 < y1 - TOL_VERIF * modelo.demanda[z, k]:
            return f"'{z}' recibiría {y2:.6g} de '{k}' en lugar de {y1:.6g}"
    violadas = verificar(modelo, v2)
    if violadas:
        return "viola " + ", ".join(violadas[:3])
    c1 = sum(modelo.costo.get(x, 0) * v1[k] for k, x in modelo.x.items())
    c2 = sum(modelo.costo.get(x, 0) * v2[k] for k, x in modelo.x.items())
    if c2 > c1:
        return f"cuesta {c2:,.6g}, más que la fase 1 ({c1:,.6g})"
    return ""
