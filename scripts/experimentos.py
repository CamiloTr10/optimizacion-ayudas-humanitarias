"""Experimentos para el informe: instancias de prueba, escalabilidad y sensibilidad.

Uso: python scripts/experimentos.py      (escribe informe/resultados/experimentos.json)

Los tiempos son de reloj en este equipo (se registra cuál) e incluyen arrancar el proceso CBC.
Cada medición del modelo completo se repite REPETICIONES veces y se reporta la mediana.
"""
import copy
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "scripts"))

import pulp  # noqa: E402

import constructor  # noqa: E402
import lector  # noqa: E402
import servicio  # noqa: E402
import solver  # noqa: E402
from generar_instancias import generar  # noqa: E402

LIMITE = 60
REPETICIONES = 3


def medir(d, exacto=True, repeticiones=REPETICIONES):
    esc = lector.desde_dict(copy.deepcopy(d))
    corridas = [servicio.optimizar(esc, LIMITE)[0] for _ in range(repeticiones)]
    res = corridas[0]
    lp, _ = servicio.optimizar(esc, LIMITE, relajar=True)
    m1 = constructor.construir(esc)
    solo_f1 = solver.resolver(m1, LIMITE, lexicografico=False)
    costo_f1 = sum(m1.costo.get(v, 0) * solo_f1.valores.get(k, 0) for k, v in m1.x.items())
    fila = {
        "Instancia": d["nombre"], "Centros": len(d["centros"]), "Zonas": len(d["zonas"]),
        "Tipos": len(d["tipos_ayuda"]), "Variables": res.n_variables, "Enteras": res.n_enteras,
        "% enteras": round(100 * res.n_enteras / res.n_variables, 1) if res.n_variables else 0,
        "Restricciones": res.n_restricciones, "Tipo": res.tipo_modelo, "Estado": res.estado,
        "Tiempo total (s)": round(statistics.median(r.tiempo for r in corridas), 3),
        "Tiempo fase 1 (s)": round(statistics.median(r.tiempo_fases[0] for r in corridas), 3),
        "Tiempo fase 2 (s)": round(statistics.median(r.tiempo_fases[1] for r in corridas), 3),
        "Nodos fase 1": res.nodos[0], "Nodos fase 2": res.nodos[1],
        "Tiempo LP (s)": round(lp.tiempo_fases[0], 3),
        "C (objetivo)": None if res.valor_objetivo is None else round(res.valor_objetivo, 6),
        "C LP": None if lp.valor_objetivo is None else round(lp.valor_objetivo, 6),
        "Cobertura global (%)": round(res.cobertura_global, 2),
        "Cobertura ponderada (%)": round(res.cobertura_ponderada, 2),
        "Demanda no satisfecha (% prom.)": round(100 - res.cobertura_global, 2) if res.demanda else None,
        "Pares con déficit": sum(f["No atendida"] > 0 for f in res.demanda),
        "Pares con demanda": len(res.demanda),
        "Costo transporte": round(res.costo_total, 2), "Costo solo fase 1": round(costo_f1, 2),
        "No atendida por tipo": {f["Tipo de ayuda"]: round(f["No atendida"], 2) for f in res.cobertura_tipo},
    }
    if res.valor_objetivo and lp.valor_objetivo:
        # Cota superior de la brecha de integralidad: la entera es la mejor encontrada con tolerancia 0.01 %
        fila["Brecha LP–entera (%)"] = max(0.0, round(100 * (lp.valor_objetivo - res.valor_objetivo) / lp.valor_objetivo, 4))
    if exacto and res.n_enteras:
        sol0 = solver.resolver(constructor.construir(esc), LIMITE, tolerancia=0, lexicografico=False)
        fila["Fase 1 con brecha 0 (s)"] = round(sol0.tiempo, 3)
        fila["Estado brecha 0"] = sol0.estado
        fila["Nodos brecha 0"] = sol0.nodos[0]
    return fila


def main():
    salida = {
        "equipo": {"sistema": platform.platform(), "procesador": platform.processor(),
                   "nucleos_logicos": os.cpu_count(), "python": platform.python_version(),
                   "pulp": pulp.__version__, "repeticiones": REPETICIONES, "limite_s": LIMITE},
        "instancias": [], "escalabilidad": [], "sensibilidad_prioridad": [],
    }
    for nombre in ("reducida_bb", "pequena", "conceptual", "mediana", "grande"):
        with open(RAIZ / "instancias" / f"{nombre}.json", encoding="utf-8") as f:
            d = json.load(f)
        fila = medir(d)
        fila["Archivo"] = f"{nombre}.json"
        salida["instancias"].append(fila)
        print(nombre, {k: fila.get(k) for k in ("Estado", "Variables", "Tiempo total (s)", "Nodos fase 1",
                                                 "Fase 1 con brecha 0 (s)", "C (objetivo)", "Costo transporte",
                                                 "Costo solo fase 1")}, flush=True)

    for n_c, n_z, n_k, semilla in ((3, 5, 3, 101), (5, 12, 5, 102), (10, 25, 8, 103), (15, 40, 10, 104),
                                   (20, 60, 12, 105), (30, 100, 12, 106), (40, 150, 12, 107)):
        t0 = time.perf_counter()
        d = generar(f"{n_c}x{n_z}x{n_k}", n_c, n_z, n_k, semilla)
        grande = n_c * n_z > 1000
        fila = medir(d, exacto=not grande, repeticiones=1 if grande else REPETICIONES)
        fila["Repeticiones"] = 1 if grande else REPETICIONES
        salida["escalabilidad"].append(fila)
        print("escala", fila["Instancia"], fila["Variables"], fila["Tiempo total (s)"], fila["Nodos fase 1"],
              fila.get("Fase 1 con brecha 0 (s)"), fila["Estado"], f"total {time.perf_counter() - t0:.1f}s", flush=True)

    with open(RAIZ / "instancias" / "conceptual.json", encoding="utf-8") as f:
        base = json.load(f)
    for etiqueta, pesos in (("Pesos 4-3-2-1 (base)", None), ("Todas iguales (1)", 1)):
        d = copy.deepcopy(base)
        if pesos:
            d["prioridades"] = {k: pesos for k in d["prioridades"]}
        r, _ = servicio.optimizar(lector.desde_dict(d))
        salida["sensibilidad_prioridad"].append({"Escenario": etiqueta,
                                                 **{f["Zona"]: round(f["Cobertura (%)"], 2) for f in r.cobertura_zona}})

    destino = RAIZ / "informe" / "resultados"
    destino.mkdir(parents=True, exist_ok=True)
    lector.escribir_json(salida, destino / "experimentos.json")
    print(json.dumps(salida["sensibilidad_prioridad"], ensure_ascii=False))


if __name__ == "__main__":
    main()
