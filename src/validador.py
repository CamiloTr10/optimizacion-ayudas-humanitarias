"""Validación semántica del escenario. Devuelve (errores, avisos) en lenguaje comprensible.

Errores: impiden optimizar. Avisos: el modelo se puede resolver, pero conviene saberlo.
"""
from __future__ import annotations

import math
import sys
from collections import defaultdict

from constructor import coeficientes
from modelos import Escenario


# Cantidades (inventarios, demandas, capacidades, costos): por encima de 2^53 un double ya no representa
# todos los enteros y CBC trata valores de ese orden como infinitos. No es un límite del dominio.
MAX_CANTIDAD = 2 ** 53


def _es_num(v) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(v)
    except OverflowError:  # enteros enormes (p. ej. 10**400) no caben en un float
        return False


def _texto(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def validar(esc: Escenario) -> tuple[list[str], list[str]]:
    errores: list[str] = []
    avisos: list[str] = []

    def numero(v, donde, minimo=0, maximo=None, estricto=False) -> bool:
        ok = _es_num(v) and (v > minimo if estricto else v >= minimo) and (maximo is None or v <= maximo)
        if not ok:
            cond = (f"> {minimo}" if estricto else f"≥ {minimo}") + (f" y ≤ {maximo:g}" if maximo is not None else "")
            errores.append(f"{donde}: debe ser un número {cond} (valor recibido: {v!r}).")
        return ok

    def booleano(v, donde) -> None:
        if not isinstance(v, bool):
            errores.append(f"{donde}: debe ser verdadero o falso (true/false); se recibió {v!r}.")

    def nombres(items, que) -> set:
        vistos = set()
        for i, it in enumerate(items, 1):
            n = it.nombre
            if not _texto(n):
                errores.append(f"{que} n.º {i}: el nombre debe ser un texto no vacío (valor recibido: {n!r}).")
                continue
            if n in vistos:
                errores.append(f"{que} '{n}': el nombre está repetido.")
            vistos.add(n)
        return vistos

    # Prioridades
    if not esc.prioridades:
        errores.append("Debe definir al menos una prioridad.")
    for p, w in esc.prioridades.items():
        if not _texto(p):
            errores.append(f"Prioridad con nombre vacío (peso {w!r}): asígnele un nombre.")
        numero(w, f"Prioridad '{p}' (peso)", estricto=True)

    # Tipos de ayuda
    if not esc.tipos_ayuda:
        errores.append("Debe definir al menos un tipo de ayuda.")
    tipos = nombres(esc.tipos_ayuda, "Tipo de ayuda")
    for t in esc.tipos_ayuda:
        booleano(t.indivisible, f"Tipo '{t.nombre}' (indivisible)")
        numero(t.peso_unitario, f"Tipo '{t.nombre}' (peso unitario)", maximo=MAX_CANTIDAD, estricto=True)
        numero(t.importancia, f"Tipo '{t.nombre}' (importancia)", estricto=True)
    indivisibles = {t.nombre for t in esc.tipos_ayuda if t.indivisible is True and _texto(t.nombre)}

    def cantidades(dic, donde, que) -> None:
        if not isinstance(dic, dict):
            errores.append(f"{donde}: '{que}' debe ser un objeto {{tipo: cantidad}}.")
            return
        for k, v in dic.items():
            if k not in tipos:
                errores.append(f"{donde}: {que} de '{k}', que no es un tipo de ayuda registrado.")
            elif numero(v, f"{donde}: {que} de '{k}'", maximo=MAX_CANTIDAD) and k in indivisibles and v != int(v):
                avisos.append(f"{donde}: {que} de '{k}' no es entera ({v}) y esa ayuda es indivisible.")

    # Centros
    if not esc.centros:
        errores.append("Debe definir al menos un centro de almacenamiento.")
    centros = nombres(esc.centros, "Centro")
    for c in esc.centros:
        donde = f"Centro '{c.nombre}'"
        numero(c.capacidad_despacho, f"{donde} (capacidad de despacho)", maximo=MAX_CANTIDAD)
        booleano(c.activo, f"{donde} (activo)")
        cantidades(c.inventario, donde, "inventario")
        cantidades(c.reserva_minima, donde, "reserva mínima")
        if isinstance(c.inventario, dict) and isinstance(c.reserva_minima, dict):
            for k, r in c.reserva_minima.items():
                inv = c.inventario.get(k, 0)
                if _es_num(r) and _es_num(inv) and r > inv:
                    avisos.append(f"{donde}: la reserva de '{k}' ({r:g}) supera el inventario ({inv:g}); "
                                  "no se despachará nada de ese tipo.")
        if c.activo is False:
            avisos.append(f"{donde} está inactivo: no despachará ayudas.")

    # Zonas
    if not esc.zonas:
        errores.append("Debe definir al menos una zona afectada.")
    zonas = nombres(esc.zonas, "Zona")
    for z in esc.zonas:
        donde = f"Zona '{z.nombre}'"
        if not _texto(z.prioridad):
            errores.append(f"{donde}: la prioridad debe ser un texto (valor recibido: {z.prioridad!r}).")
        elif z.prioridad not in esc.prioridades:
            errores.append(f"{donde}: la prioridad '{z.prioridad}' no está definida "
                           f"(opciones: {', '.join(map(str, esc.prioridades))}).")
        if not (isinstance(z.poblacion, int) and not isinstance(z.poblacion, bool) and z.poblacion >= 0):
            errores.append(f"{donde} (población): debe ser un entero ≥ 0 (valor recibido: {z.poblacion!r}).")
        numero(z.cobertura_minima, f"{donde} (cobertura mínima)", 0, 1)
        cantidades(z.demanda, donde, "demanda")

    # Rutas
    pares = set()
    for i, r in enumerate(esc.rutas, 1):
        donde = f"Ruta {r.origen} → {r.destino}"
        if not (_texto(r.origen) and _texto(r.destino)):
            errores.append(f"Ruta n.º {i}: origen y destino deben ser textos "
                           f"(valores recibidos: {r.origen!r}, {r.destino!r}).")
        else:
            if r.origen not in centros:
                errores.append(f"Ruta n.º {i}: el centro de origen '{r.origen}' no existe.")
            if r.destino not in zonas:
                errores.append(f"Ruta n.º {i}: la zona de destino '{r.destino}' no existe.")
            if (r.origen, r.destino) in pares:
                errores.append(f"{donde}: la ruta está repetida.")
            pares.add((r.origen, r.destino))
        numero(r.costo, f"{donde} (costo)", maximo=MAX_CANTIDAD)
        numero(r.capacidad, f"{donde} (capacidad)", maximo=MAX_CANTIDAD)
        booleano(r.disponible, f"{donde} (disponible)")

    if esc.presupuesto_maximo is not None:
        numero(esc.presupuesto_maximo, "Presupuesto máximo de transporte", maximo=MAX_CANTIDAD)

    if errores:  # los avisos globales suponen datos consistentes
        return errores, avisos

    activos = {c.nombre: c for c in esc.centros if c.activo}
    alcanzan = defaultdict(list)  # zona -> centros activos con ruta disponible
    for r in esc.rutas:
        if r.disponible and r.origen in activos:
            alcanzan[r.destino].append(activos[r.origen])
    for z in esc.zonas:
        if sum(z.demanda.values()) > 0 and not alcanzan[z.nombre]:
            avisos.append(f"Zona '{z.nombre}': no tiene rutas disponibles desde centros activos; "
                          "su demanda quedará sin atender.")
        if z.cobertura_minima > 0:
            for k, d in z.demanda.items():
                alcanzable = sum(max(0, c.inventario.get(k, 0) - c.reserva_minima.get(k, 0)) for c in alcanzan[z.nombre])
                if alcanzable < z.cobertura_minima * d:
                    avisos.append(f"Zona '{z.nombre}': exige {z.cobertura_minima:.0%} de '{k}' "
                                  f"({z.cobertura_minima * d:g} u.) pero solo hay {alcanzable:g} u. alcanzables; "
                                  "el modelo será infactible.")
                elif k in indivisibles and math.ceil(z.cobertura_minima * d - 1e-9) > d:
                    avisos.append(f"Zona '{z.nombre}': '{k}' es indivisible y exige al menos "
                                  f"{math.ceil(z.cobertura_minima * d - 1e-9)} u., más que su demanda ({d:g}); "
                                  "el modelo será infactible.")
    # Coeficientes del objetivo (w·α/(S·d)): deben ser representables; si su rango es extremo, CBC pierde precisión
    coefs = list(coeficientes(esc).values())
    # Con un rango mayor que 1/ε (ε = épsilon de la máquina) el término menor no pesa nada al sumarlo al mayor
    if any(not (math.isfinite(c) and c > 0) for c in coefs) or (coefs and not max(coefs) / min(coefs) <= 1 / sys.float_info.epsilon):
        errores.append("Las prioridades, importancias y demandas tienen magnitudes tan dispares que los coeficientes "
                       "del objetivo (peso·importancia/demanda) no se pueden representar ni comparar en coma flotante. "
                       "Use valores en rangos comparables (por ejemplo, otra unidad para la demanda).")
        return errores, avisos
    if coefs and max(coefs) / min(coefs) > 1e7:
        avisos.append(f"Los coeficientes de cobertura (peso·importancia/demanda) varían en un factor de "
                      f"{max(coefs) / min(coefs):.1e}; con rangos tan amplios el solver puede perder precisión.")
    for t in esc.tipos_ayuda:
        k = t.nombre
        oferta = sum(max(0, c.inventario.get(k, 0) - c.reserva_minima.get(k, 0)) for c in activos.values())
        demanda = sum(z.demanda.get(k, 0) for z in esc.zonas)
        if demanda > oferta:
            avisos.append(f"'{k}': demanda total {demanda:g} > inventario despachable {oferta:g}; "
                          f"quedará demanda sin cubrir (déficit mínimo {demanda - oferta:g}).")
    return errores, avisos
