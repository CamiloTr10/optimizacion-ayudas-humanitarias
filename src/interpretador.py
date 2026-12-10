"""Interpretación de la solución: convierte los valores del solver en indicadores y tablas.

Los cálculos usan los valores del solver sin redondear (solo se ajustan al entero más cercano las
variables enteras del modelo resuelto). El redondeo es solo de presentación y lo hace la interfaz.
Las tablas son listas de dict en formato largo; sus claves son los encabezados que ve el usuario.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import pulp

from constructor import Modelo, coeficientes
from modelos import Escenario
from solver import CON_SOLUCION, TOL_VERIF, Solucion

RUIDO = 1e-9  # diferencia relativa que se considera error de coma flotante (no una cantidad real)


@dataclass
class Resultado:
    escenario: str
    estado: str
    mensaje: str
    tipo_modelo: str
    n_variables: int
    n_enteras: int
    n_restricciones: int
    tiempo: float
    valor_objetivo: float | None        # C = cobertura ponderada en [0,1] (objetivo de la fase 1)
    cobertura_global: float = 0.0       # % promedio de (atendido/demanda) sobre pares (zona, tipo) con demanda
    cobertura_ponderada: float = 0.0    # % = 100·C
    costo_total: float = 0.0
    cobertura_zona: list = field(default_factory=list)
    cobertura_tipo: list = field(default_factory=list)
    demanda: list = field(default_factory=list)          # atendida y no atendida por (zona, tipo)
    envios: list = field(default_factory=list)
    despacho_centro: list = field(default_factory=list)  # carga despachada vs capacidad
    enviado_centro: list = field(default_factory=list)   # (centro, tipo) -> unidades enviadas
    recibido_zona: list = field(default_factory=list)    # (zona, tipo) -> unidades recibidas y orígenes
    rutas_usadas: list = field(default_factory=list)
    inventario_restante: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    tiempo_fases: tuple = (0.0, 0.0)
    nodos: tuple = (None, None)


def _pct(a, b):
    return 100 * a / b if b else None


def _limpio(v, magnitud, exacto):
    """Residuo (demanda o inventario − lo enviado) listo para publicar.

    Ayudas enteras: aritmética exacta, sin ajuste. Continuas: un residuo negativo dentro de la tolerancia
    con que ya se verificó la solución (TOL_VERIF) es un sobrepaso numérico y vale 0; un residuo positivo
    solo se anula si es error de coma flotante (RUIDO), así no se ocultan déficits ni reservas reales.
    """
    if exacto:
        return v
    tol = (TOL_VERIF if v < 0 else RUIDO) * max(1.0, abs(magnitud))
    return 0.0 if abs(v) <= tol else v


def interpretar(esc: Escenario, modelo: Modelo, sol: Solucion) -> Resultado:
    res = Resultado(esc.nombre, sol.estado, sol.mensaje, modelo.tipo, sol.n_variables, sol.n_enteras,
                    sol.n_restricciones, sol.tiempo, sol.valor_objetivo,
                    tiempo_fases=sol.tiempo_fases, nodos=sol.nodos)
    if sol.estado not in CON_SOLUCION:
        return res

    tipos = {t.nombre: t for t in esc.tipos_ayuda}
    rutas = {(r.origen, r.destino): r for r in esc.rutas}
    x = {}
    for clave, v in sol.valores.items():
        q = round(v) if modelo.x[clave].cat == pulp.LpInteger else v  # la relajación conserva sus fracciones
        if q > 1e-9:
            x[clave] = q

    y, enviado, carga_ruta, costo_ruta = defaultdict(float), defaultdict(float), defaultdict(float), defaultdict(float)
    origenes = defaultdict(list)
    for (c, z, k), q in x.items():
        y[z, k] += q
        enviado[c, k] += q
        carga_ruta[c, z] += q * tipos[k].peso_unitario
        costo_ruta[c, z] += q * rutas[c, z].costo
        origenes[z, k].append(c)

    for c in esc.centros:
        for z in esc.zonas:
            for k in tipos:
                q = x.get((c.nombre, z.nombre, k))
                if q:
                    t = rutas[c.nombre, z.nombre].costo
                    res.envios.append({"Centro": c.nombre, "Zona": z.nombre, "Tipo de ayuda": k, "Cantidad": q,
                                       "Costo unitario": t, "Costo": q * t})
    res.costo_total = sum(costo_ruta.values())

    # Las cantidades de una ayuda indivisible son enteras (salvo en la relajación): sus residuos son exactos
    exacto = {k: t.indivisible and modelo.tipo != "LP (relajación)" for k, t in tipos.items()}

    # Demanda atendida / no atendida e indicadores globales (desde las razones exactas)
    razones = []
    for z in esc.zonas:
        for k in tipos:
            d = z.demanda.get(k, 0)
            if d > 0:
                a = y[z.nombre, k]
                razones.append((z.nombre, a / d))
                res.demanda.append({"Zona": z.nombre, "Prioridad": z.prioridad, "Tipo de ayuda": k, "Demanda": d,
                                    "Atendida": a, "No atendida": _limpio(d - a, d, exacto[k]),
                                    "Cobertura (%)": _pct(a, d)})
    if razones:
        res.cobertura_global = 100 * sum(r for _, r in razones) / len(razones)
        res.cobertura_ponderada = 100 * sum(c * y[par] for par, c in coeficientes(esc).items())

    for z in esc.zonas:
        propias = [r for n, r in razones if n == z.nombre]
        filas = [f for f in res.demanda if f["Zona"] == z.nombre]
        res.cobertura_zona.append({
            "Zona": z.nombre, "Prioridad": z.prioridad, "Peso": esc.prioridades[z.prioridad], "Población": z.poblacion,
            "Cobertura (%)": 100 * sum(propias) / len(propias) if propias else None,
            "Tipos cubiertos al 100 %": f"{sum(f['No atendida'] == 0 for f in filas)}/{len(filas)}"})
    for k in tipos:
        d = sum(z.demanda.get(k, 0) for z in esc.zonas)
        a = sum(y[z.nombre, k] for z in esc.zonas)
        res.cobertura_tipo.append({"Tipo de ayuda": k, "Demanda": d, "Atendida": a,
                                   "No atendida": _limpio(d - a, d, exacto[k]), "Cobertura (%)": _pct(a, d)})

    for c in esc.centros:
        carga = sum(enviado[c.nombre, k] * tipos[k].peso_unitario for k in tipos)
        res.despacho_centro.append({"Centro": c.nombre, "Activo": "Sí" if c.activo else "No",
                                    "Carga despachada": carga, "Capacidad despacho": c.capacidad_despacho,
                                    "Uso (%)": _pct(carga, c.capacidad_despacho)})
        for k in tipos:
            inv = c.inventario.get(k, 0)
            if enviado[c.nombre, k]:
                res.enviado_centro.append({"Centro": c.nombre, "Tipo de ayuda": k, "Enviado": enviado[c.nombre, k]})
            res.inventario_restante.append({"Centro": c.nombre, "Tipo de ayuda": k, "Inventario inicial": inv,
                                            "Reserva mínima": c.reserva_minima.get(k, 0),
                                            "Enviado": enviado[c.nombre, k],
                                            "Restante": _limpio(inv - enviado[c.nombre, k], inv, exacto[k])})

    for z in esc.zonas:
        for k in tipos:
            if y[z.nombre, k]:
                res.recibido_zona.append({"Zona": z.nombre, "Tipo de ayuda": k, "Recibido": y[z.nombre, k],
                                          "Recibe desde": ", ".join(origenes[z.nombre, k])})

    for r in esc.rutas:
        carga = carga_ruta.get((r.origen, r.destino), 0)
        if carga > 0:
            res.rutas_usadas.append({"Origen": r.origen, "Destino": r.destino, "Carga": carga,
                                     "Capacidad": r.capacidad, "Uso (%)": _pct(carga, r.capacidad),
                                     "Costo unitario": r.costo, "Costo": costo_ruta[r.origen, r.destino]})
    return res
