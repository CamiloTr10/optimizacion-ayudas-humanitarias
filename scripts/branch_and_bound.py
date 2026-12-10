"""Branch and Bound explícito sobre la instancia reducida (apoyo al análisis manual del informe).

Se aplica a la fase 1 del modelo (máxima cobertura ponderada C), que es la que tiene variables enteras
relevantes para el análisis. Cada nodo resuelve la relajación lineal con cotas extra sobre las enteras.
Regla de ramificación: variable más fraccionaria (empate: la primera). Exploración en profundidad,
rama "≤ piso" primero. Poda por infactibilidad, por cota (Z_LP ≤ incumbente) e integralidad.

Uso: python scripts/branch_and_bound.py [instancia.json]
"""
import json
import math
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

import pulp  # noqa: E402

import constructor  # noqa: E402
import lector  # noqa: E402
import servicio  # noqa: E402
import validador  # noqa: E402

EPS = 1e-6


def branch_and_bound(esc):
    errores, _ = validador.validar(esc)
    if errores:
        raise servicio.ErrorValidacion(errores)
    m = constructor.construir(esc, relajar=True)
    nombres = {v.name: f"{c} → {z} ({k})" for (c, z, k), v in m.x.items()}
    if m.conflictos:  # mínimos imposibles que el constructor no puede escribir como ecuación
        raiz = {"id": 0, "padre": None, "rama": "raíz (relajación lineal)", "Z_LP": None, "valores": {},
                "cotas": {}, "nivel": 0, "accion": "Podado por infactibilidad: " + " ".join(m.conflictos)}
        return {"nombres": nombres, "nodos": [raiz], "incumbente": None}
    tipos = {t.nombre: t for t in esc.tipos_ayuda}
    enteras = [v for (c, z, k), v in m.x.items() if tipos[k].indivisible]

    def resolver_lp(cotas):
        for v in m.x.values():
            v.lowBound, v.upBound = cotas.get(v.name, (0, None))
        st = m.problema.solve(pulp.PULP_CBC_CMD(msg=False))
        if pulp.LpStatus[st] != "Optimal":
            return None, {}
        return pulp.value(m.problema.objective) / m.escala, {v.name: round(v.varValue, 6) for v in m.x.values()}

    nodos, incumbente = [], None
    pila = [(None, {}, "raíz (relajación lineal)")]
    while pila:
        padre, cotas, rama = pila.pop()
        z, vals = resolver_lp(cotas)
        nodo = {"id": len(nodos), "padre": padre, "rama": rama, "Z_LP": None if z is None else round(z, 6),
                "valores": vals, "cotas": {k: list(v) for k, v in cotas.items()}}
        nodos.append(nodo)
        if z is None:
            nodo["accion"] = "Podado por infactibilidad"
            continue
        if incumbente and z <= incumbente["Z"] + EPS:
            nodo["accion"] = f"Podado por cota: Z_LP = {z:.6f} ≤ incumbente {incumbente['Z']:.6f}"
            continue
        frac = [(min(vals[v.name] % 1, 1 - vals[v.name] % 1), v.name) for v in enteras
                if min(vals[v.name] % 1, 1 - vals[v.name] % 1) > EPS]
        if not frac:
            incumbente = {"Z": z, "valores": vals, "nodo": nodo["id"]}
            nodo["accion"] = "Solución entera: nueva incumbente (cota inferior)"
            continue
        fr = max(f for f, _ in frac)
        var = next(n for f, n in frac if abs(f - fr) < EPS)  # más fraccionaria; empate -> la primera
        val = vals[var]
        lo, hi = cotas.get(var, (0, None))
        nodo["accion"] = f"Ramificar en {var} = {val:.4f}"
        nodo["variables_fraccionarias"] = [n for _, n in frac]
        pila.append((nodo["id"], {**cotas, var: (math.ceil(val), hi)}, f"{var} ≥ {math.ceil(val)}"))
        pila.append((nodo["id"], {**cotas, var: (lo, math.floor(val))}, f"{var} ≤ {math.floor(val)}"))
    return {"nombres": nombres, "nodos": nodos, "incumbente": incumbente}


if __name__ == "__main__":
    archivo = sys.argv[1] if len(sys.argv) > 1 else RAIZ / "instancias" / "reducida_bb.json"
    esc = lector.cargar(archivo)
    bb = branch_and_bound(esc)
    res, _ = servicio.optimizar(esc)
    bb["software"] = {"Z": res.valor_objetivo, "estado": res.estado,
                      "envios": [(e["Centro"], e["Zona"], e["Cantidad"]) for e in res.envios]}
    for k, v in bb["nombres"].items():
        print(f"{k} = {v}")
    for n in bb["nodos"]:
        nivel, p = 0, n["padre"]
        while p is not None:
            nivel, p = nivel + 1, bb["nodos"][p]["padre"]
        n["nivel"] = nivel
        print(f"{'  ' * nivel}N{n['id']} [{n['rama']}] Z_LP={n['Z_LP']} {n['valores']} -> {n['accion']}")
    inc = bb["incumbente"]
    print("Incumbente final:", "ninguna (problema infactible)" if inc is None else (inc["Z"], inc["valores"]))
    print("Software (CBC):", bb["software"])
    destino = RAIZ / "informe" / "resultados"
    destino.mkdir(parents=True, exist_ok=True)
    with open(destino / "branch_and_bound.json", "w", encoding="utf-8") as f:
        json.dump(bb, f, ensure_ascii=False, indent=2)
