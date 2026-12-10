"""Construcción automática del modelo de optimización (el modelo está en el informe, secciones 3 a 7).

Escenario validado -> problema PuLP con variables, objetivo de la fase 1 (cobertura) y restricciones.
La fase 2 (costo) la arma el solver con las expresiones `cobertura` y `costo` que se guardan aquí.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import pulp

from modelos import Escenario


@dataclass
class Modelo:
    problema: pulp.LpProblem      # fase 1: max K·C sujeto a todas las restricciones
    x: dict                       # (centro, zona, tipo) -> LpVariable
    tipo: str                     # "LP", "MILP", "ILP" o "LP (relajación)"
    cobertura: object = None      # expresión K·C (C = cobertura ponderada en [0,1])
    costo: object = None          # expresión Σ t·x
    escala: float = 1.0           # K: C = valor de `cobertura` / K
    leyenda: dict = field(default_factory=dict)      # nombre de variable / restricción -> significado
    conflictos: list = field(default_factory=list)   # infactibilidades evidentes detectadas al construir
    demanda: dict = field(default_factory=dict)      # (zona, tipo) -> demanda > 0


def coeficientes(esc: Escenario) -> dict:
    """(zona, tipo) -> w·α/(S·d), el aporte de cada unidad a C, para los pares con demanda > 0.

    Pesos e importancias se dividen antes por su máximo: el resultado es el mismo, pero los productos
    w·α no se desbordan ni se anulan con valores extremos (p. ej. 1e200·1e200 o 1e-200·1e-200).
    """
    wmax = max(esc.prioridades.values())
    amax = max(t.importancia for t in esc.tipos_ayuda)
    w = {z.nombre: esc.prioridades[z.prioridad] / wmax for z in esc.zonas}
    a = {t.nombre: t.importancia / amax for t in esc.tipos_ayuda}
    D = {(z.nombre, k): z.demanda.get(k, 0) for z in esc.zonas for k in a if z.demanda.get(k, 0) > 0}
    S = sum(w[z] * a[k] for (z, k) in D)
    return {(z, k): w[z] * a[k] / S / d for (z, k), d in D.items()}


def construir(esc: Escenario, relajar: bool = False) -> Modelo:
    """relajar=True quita la integralidad (relajación lineal, usada en el análisis de Branch and Bound)."""
    tipos = {t.nombre: t for t in esc.tipos_ayuda}
    centros = {c.nombre: c for c in esc.centros if c.activo}
    zonas = {z.nombre: z for z in esc.zonas}
    # R: rutas usables (existen, disponibles y con centro activo). Bloqueadas/inexistentes => sin variable (x = 0).
    rutas = {(r.origen, r.destino): r for r in esc.rutas
             if r.disponible and r.origen in centros and r.destino in zonas}
    # D: pares (zona, tipo) con demanda positiva
    D = {(z.nombre, k): z.demanda.get(k, 0) for z in esc.zonas for k in tipos if z.demanda.get(k, 0) > 0}
    # Inventario despachable I = max(0, inventario − reserva mínima)  (restricción adicional A2)
    I = {(c, k): max(0.0, cen.inventario.get(k, 0) - cen.reserva_minima.get(k, 0))
         for c, cen in centros.items() for k in tipos}

    # Índices 1..n solo para nombres cortos en el archivo LP
    ic = {c: i for i, c in enumerate((c.nombre for c in esc.centros), 1)}
    iz = {z: i for i, z in enumerate(zonas, 1)}
    ik = {k: i for i, k in enumerate(tipos, 1)}

    prob = pulp.LpProblem("distribucion_ayudas_humanitarias", pulp.LpMaximize)
    leyenda: dict[str, str] = {}
    x: dict = {}
    for (c, z) in rutas:
        for k in tipos:
            if (z, k) in D and I[c, k] > 0:  # sin demanda o sin inventario la variable sería 0: no se crea
                nombre = f"x_C{ic[c]}_Z{iz[z]}_K{ik[k]}"
                entera = tipos[k].indivisible and not relajar
                x[c, z, k] = pulp.LpVariable(nombre, lowBound=0, cat=pulp.LpInteger if entera else pulp.LpContinuous)
                leyenda[nombre] = f"unidades de '{k}' enviadas de '{c}' a '{z}'" + (" (entera)" if entera else "")

    por_ck, por_c, por_cz, por_zk = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    for (c, z, k), v in x.items():
        s = tipos[k].peso_unitario
        por_ck[c, k].append(v)
        por_c[c].append(s * v)
        por_cz[c, z].append(s * v)
        por_zk[z, k].append(v)

    # Fase 1: C = (1/S) Σ w_z α_k x / d  (cobertura relativa ponderada, C ∈ [0,1]).
    # Al solver se entrega K·C con K = 100 / (mayor coeficiente normalizado): el coeficiente mayor vale 100.
    # Como los coeficientes normalizados no cambian si se multiplican todos los pesos por una constante,
    # el modelo que recibe CBC tampoco cambia (invariancia de escala; evita coeficientes < tolerancias de CBC).
    coef = coeficientes(esc)
    K = 100 / max((coef[z, k] for (_, z, k) in x), default=1.0)
    cobertura = pulp.lpSum(K * coef[z, k] * v for (c, z, k), v in x.items())
    costo = pulp.lpSum(rutas[c, z].costo * v for (c, z, k), v in x.items())
    prob += cobertura, "K_por_cobertura_ponderada"

    # (1) Inventario y (A2) reserva mínima
    for (c, k), vs in por_ck.items():
        prob += pulp.lpSum(vs) <= I[c, k], f"inventario_C{ic[c]}_K{ik[k]}"
    # (2) Capacidad de despacho del centro (en carga = peso_unitario × unidades)
    for c, vs in por_c.items():
        prob += pulp.lpSum(vs) <= centros[c].capacidad_despacho, f"despacho_C{ic[c]}"
    # (3) Capacidad de la ruta
    for (c, z), vs in por_cz.items():
        prob += pulp.lpSum(vs) <= rutas[c, z].capacidad, f"ruta_C{ic[c]}_Z{iz[z]}"
    # (5) Atendido ≤ demanda  (u = d − atendido ≥ 0: demanda parcialmente insatisfecha, (6))
    conflictos = []
    for (z, k), d in D.items():
        vs = por_zk.get((z, k))
        if vs:
            prob += pulp.lpSum(vs) <= d, f"demanda_Z{iz[z]}_K{ik[k]}"
        # (A1) Cobertura mínima por zona
        m = zonas[z].cobertura_minima
        if m > 0:
            if vs:
                prob += pulp.lpSum(vs) >= m * d, f"cobertura_min_Z{iz[z]}_K{ik[k]}"
            else:
                conflictos.append(f"La zona '{z}' exige {m:.0%} de '{k}', pero ningún centro activo con "
                                  "inventario tiene ruta disponible hacia ella.")
    # (A3) Presupuesto global de transporte
    if esc.presupuesto_maximo is not None and x:
        prob += costo <= esc.presupuesto_maximo, "presupuesto_transporte"

    leyenda.update({
        "objetivo (fase 1)": f"maximizar K·C, C = cobertura ponderada ∈ [0,1], K = {K:.6g}",
        "fase 2": "minimizar Σ costo·x con un piso por cada par (zona, ayuda): Σ_c x/d ≥ y*/d, con y* lo atendido "
                  "en la fase 1 (redondeado si es entero; ×(1 − 1e-9) si es continuo). Se acepta solo si, verificada "
                  "fuera de CBC, no reduce lo atendido de ningún par ni encarece el plan",
        "inventario_Ci_Kk": "lo enviado de k desde i no supera max(0, inventario − reserva)",
        "despacho_Ci": "la carga total despachada por i no supera su capacidad",
        "ruta_Ci_Zj": "la carga por la ruta i→j no supera su capacidad",
        "demanda_Zj_Kk": "lo recibido de k por j no supera su demanda",
        "cobertura_min_Zj_Kk": "lo recibido de k por j es al menos la fracción mínima de su demanda",
        "presupuesto_transporte": "el costo total de transporte no supera el presupuesto",
    })

    enteras = sum(v.cat == pulp.LpInteger for v in x.values())
    if relajar:
        tipo = "LP (relajación)"
    else:
        tipo = "LP" if enteras == 0 else ("ILP" if enteras == len(x) else "MILP")
    return Modelo(prob, x, tipo, cobertura, costo, K, leyenda, conflictos, D)
