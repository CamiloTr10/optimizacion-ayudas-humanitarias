"""Genera instancias de prueba reproducibles (semilla fija) en instancias/.

Uso: python scripts/generar_instancias.py
"""
import json
import random
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

import lector  # noqa: E402
import servicio  # noqa: E402

# nombre, indivisible, peso unitario (carga), consumo por persona afectada
CATALOGO = [
    ("Agua (litros)", False, 1, 3.0),
    ("Kit de mercado", True, 12, 0.25),
    ("Kit de aseo", True, 2, 0.25),
    ("Kit de cocina", True, 4, 0.10),
    ("Kit de descanso", True, 6, 0.20),
    ("Kit primera infancia", True, 3, 0.05),
    ("Medicamentos básicos (kg)", False, 1, 0.05),
    ("Cobija", True, 1.5, 0.50),
    ("Carpa familiar", True, 15, 0.05),
    ("Linterna", True, 0.5, 0.10),
    ("Filtro de agua", True, 2, 0.05),
    ("Kit higiene femenina", True, 0.8, 0.12),
]
PRIORIDADES = {"Crítica": 4, "Alta": 3, "Media": 2, "Baja": 1}


def generar(nombre, n_c, n_z, n_k, semilla, p_bloqueo=0.12, p_sin_ruta=0.15, cob_min=0.2):
    rnd = random.Random(semilla)
    tipos = CATALOGO[:n_k]
    zonas, carga_zona = [], {}
    for j in range(1, n_z + 1):
        pob = rnd.randint(150, 2500)
        pri = rnd.choices(list(PRIORIDADES), weights=[2, 3, 3, 2])[0]
        dem = {}
        for k, ind, s, tasa in tipos:
            if rnd.random() < 0.85:  # no todas las zonas piden todos los tipos
                v = pob * tasa * rnd.uniform(0.7, 1.3)
                dem[k] = max(1, round(v)) if ind else round(v, 1)
        z = f"Zona {j:02d}"
        carga_zona[z] = sum(q * next(t[2] for t in tipos if t[0] == k) for k, q in dem.items())
        zonas.append({"nombre": z, "poblacion": pob, "prioridad": pri, "demanda": dem,
                      "cobertura_minima": cob_min if pri == "Crítica" else 0.0})

    centros = [{"nombre": f"Centro {i:02d}", "activo": True, "capacidad_despacho": 0,
                "inventario": {}, "reserva_minima": {}} for i in range(1, n_c + 1)]
    for k, ind, s, _ in tipos:
        total = sum(z["demanda"].get(k, 0) for z in zonas) * rnd.uniform(0.6, 1.0)  # oferta < demanda
        pesos = [0 if rnd.random() < 0.2 else rnd.random() for _ in centros]
        if not any(pesos):
            pesos[0] = 1
        for c, p in zip(centros, pesos):
            q = total * p / sum(pesos)
            if q > 0:
                c["inventario"][k] = round(q) if ind else round(q, 1)
    for c in centros:
        carga = sum(q * next(t[2] for t in tipos if t[0] == k) for k, q in c["inventario"].items())
        c["capacidad_despacho"] = round(carga * rnd.uniform(0.6, 1.0))
    # reserva mínima del 5 % en el primer centro (restricción adicional A2)
    centros[0]["reserva_minima"] = {k: round(q * 0.05) for k, q in centros[0]["inventario"].items()}
    if n_c >= 8:
        centros[-1]["activo"] = False  # un centro inactivo en instancias grandes

    rutas = []
    for z in zonas:
        propias = []
        for c in centros:
            if rnd.random() < p_sin_ruta:
                continue
            propias.append({"origen": c["nombre"], "destino": z["nombre"], "costo": round(rnd.uniform(1, 10), 1),
                            "capacidad": round(carga_zona[z["nombre"]] * rnd.uniform(0.3, 0.9)),
                            "disponible": rnd.random() >= p_bloqueo})
        if not any(r["disponible"] for r in propias):  # toda zona con al menos una ruta disponible
            c = rnd.choice(centros[:-1] if n_c >= 8 else centros)
            propias = [r for r in propias if r["origen"] != c["nombre"]]
            propias.append({"origen": c["nombre"], "destino": z["nombre"], "costo": round(rnd.uniform(1, 10), 1),
                            "capacidad": round(carga_zona[z["nombre"]] * 0.6), "disponible": True})
        rutas += propias

    d = {"nombre": nombre, "presupuesto_maximo": None, "prioridades": dict(PRIORIDADES),
         "tipos_ayuda": [{"nombre": k, "indivisible": ind, "peso_unitario": s, "importancia": 1}
                         for k, ind, s, _ in tipos],
         "centros": centros, "zonas": zonas, "rutas": rutas}
    # Si la cobertura mínima de zonas críticas resulta imposible, se relaja (10 %, luego 0 %)
    for m in (cob_min, 0.1, 0.0):
        for z in d["zonas"]:
            if z["prioridad"] == "Crítica":
                z["cobertura_minima"] = m
        r, _ = servicio.optimizar(lector.desde_dict(d))
        if r.estado != "Infactible":
            break
    return d


INSTANCIAS = {
    "pequena.json": ("Instancia pequeña (3 centros, 4 zonas, 3 tipos)", 3, 4, 3, 11),
    "mediana.json": ("Instancia mediana (5 centros, 12 zonas, 5 tipos)", 5, 12, 5, 22),
    "grande.json": ("Instancia grande (10 centros, 25 zonas, 8 tipos)", 10, 25, 8, 33),
}

if __name__ == "__main__":
    for archivo, args in INSTANCIAS.items():
        d = generar(*args)
        with open(RAIZ / "instancias" / archivo, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        print(f"{archivo}: {len(d['centros'])} centros, {len(d['zonas'])} zonas, {len(d['tipos_ayuda'])} tipos, "
              f"{len(d['rutas'])} rutas")
