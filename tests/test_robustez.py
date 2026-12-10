"""Pruebas de robustez: factibilidad de lo publicado, escala de los pesos, validación y archivos."""
import copy
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "scripts"))

import lector  # noqa: E402
import servicio  # noqa: E402
import validador  # noqa: E402
from branch_and_bound import branch_and_bound  # noqa: E402

TOL = 1e-6  # tolerancia relativa de factibilidad (CBC trabaja con ~1e-7)


def datos(nombre):
    with open(RAIZ / "instancias" / nombre, encoding="utf-8") as f:
        return json.load(f)


def minimo(peso=1, costo=1):
    return {"prioridades": {"P": peso}, "tipos_ayuda": [{"nombre": "Agua"}],
            "centros": [{"nombre": "C", "capacidad_despacho": 1, "inventario": {"Agua": 1}}],
            "zonas": [{"nombre": "Z", "prioridad": "P", "demanda": {"Agua": 1}}],
            "rutas": [{"origen": "C", "destino": "Z", "costo": costo, "capacidad": 1}]}


def verificar_factible(test, d, r):
    """Recalcula todas las restricciones desde la tabla de envíos (sin confiar en el modelo)."""
    tipos = {t["nombre"]: t for t in d["tipos_ayuda"]}
    centros = {c["nombre"]: c for c in d["centros"]}
    zonas = {z["nombre"]: z for z in d["zonas"]}
    rutas = {(x["origen"], x["destino"]): x for x in d["rutas"]}
    env, carga_c, carga_r, recibido = {}, {}, {}, {}
    for e in r.envios:
        c, z, k, q = e["Centro"], e["Zona"], e["Tipo de ayuda"], e["Cantidad"]
        test.assertGreaterEqual(q, 0)
        test.assertTrue(rutas[c, z].get("disponible", True), f"ruta bloqueada usada {c}->{z}")
        test.assertTrue(centros[c].get("activo", True), f"centro inactivo despacha: {c}")
        if tipos[k].get("indivisible", False):
            test.assertEqual(q, round(q))
        s = tipos[k].get("peso_unitario", 1)
        env[c, k] = env.get((c, k), 0) + q
        carga_c[c] = carga_c.get(c, 0) + s * q
        carga_r[c, z] = carga_r.get((c, z), 0) + s * q
        recibido[z, k] = recibido.get((z, k), 0) + q
    for (c, k), q in env.items():
        cen = centros[c]
        disp = max(0, cen["inventario"].get(k, 0) - cen.get("reserva_minima", {}).get(k, 0))
        test.assertLessEqual(q, disp * (1 + TOL) + TOL)
    for c, q in carga_c.items():
        test.assertLessEqual(q, centros[c]["capacidad_despacho"] * (1 + TOL) + TOL)
    for (c, z), q in carga_r.items():
        test.assertLessEqual(q, rutas[c, z]["capacidad"] * (1 + TOL) + TOL)
    for z in zonas.values():
        for k, dem in z["demanda"].items():
            q = recibido.get((z["nombre"], k), 0)
            test.assertLessEqual(q, dem * (1 + TOL) + TOL)
            test.assertGreaterEqual(q, z.get("cobertura_minima", 0) * dem * (1 - TOL) - TOL)
    for f in r.demanda:
        test.assertGreaterEqual(f["No atendida"], 0)
        test.assertLessEqual(f["Cobertura (%)"], 100 + TOL)


class TestRedondeo(unittest.TestCase):
    def test_relajacion_conserva_fracciones_y_es_factible(self):
        d = datos("reducida_bb.json")
        r, _ = servicio.optimizar(lector.desde_dict(d), relajar=True)
        cant = {(e["Centro"], e["Zona"]): e["Cantidad"] for e in r.envios}
        self.assertAlmostEqual(cant["Centro A", "Zona 2"], 8 / 3, places=5)
        carga_a = next(f["Carga despachada"] for f in r.despacho_centro if f["Centro"] == "Centro A")
        self.assertLessEqual(carga_a, 20 + TOL)

    def test_continua_con_cantidades_pequenas(self):
        d = minimo()
        d["tipos_ayuda"][0]["peso_unitario"] = 100000
        d["centros"][0].update(capacidad_despacho=12345.678, inventario={"Agua": 0.12345678})
        d["zonas"][0]["demanda"] = {"Agua": 0.12345678}
        d["rutas"][0]["capacidad"] = 12345.678
        r, _ = servicio.optimizar(lector.desde_dict(d))
        verificar_factible(self, d, r)

    def test_soluciones_publicadas_son_factibles(self):
        for nombre in ("conceptual.json", "grande.json", "mediana.json"):
            d = datos(nombre)
            r, _ = servicio.optimizar(lector.desde_dict(d))
            with self.subTest(nombre):
                verificar_factible(self, d, r)


class TestEscala(unittest.TestCase):
    def test_invariante_al_reescalar_prioridades(self):
        for peso in (1, 1e-8, 1e-10, 1e-12, 1e6):
            r, _ = servicio.optimizar(lector.desde_dict(minimo(peso)))
            with self.subTest(peso=peso):
                self.assertEqual(r.estado, "Óptima")
                self.assertAlmostEqual(r.cobertura_global, 100, places=6)

    def test_conceptual_igual_con_pesos_multiplicados(self):
        d = datos("conceptual.json")
        base, _ = servicio.optimizar(lector.desde_dict(d))
        d["prioridades"] = {k: v * 1e-9 for k, v in d["prioridades"].items()}
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertAlmostEqual(r.cobertura_ponderada, base.cobertura_ponderada, places=3)


class TestObjetivo(unittest.TestCase):
    def test_costos_cero_no_rompe(self):
        r, _ = servicio.optimizar(lector.desde_dict(minimo(costo=0)))
        self.assertEqual((r.estado, r.costo_total), ("Óptima", 0))

    def test_costo_no_sacrifica_cobertura(self):
        # Caso que antes fallaba: prioridades 1000 y 1, costos 0 y 1, recursos suficientes
        d = {"prioridades": {"Alta": 1000, "Baja": 1}, "tipos_ayuda": [{"nombre": "Kit", "indivisible": True}],
             "centros": [{"nombre": "C", "capacidad_despacho": 10, "inventario": {"Kit": 2}}],
             "zonas": [{"nombre": "Z1", "prioridad": "Alta", "demanda": {"Kit": 1}},
                       {"nombre": "Z2", "prioridad": "Baja", "demanda": {"Kit": 1}}],
             "rutas": [{"origen": "C", "destino": "Z1", "costo": 0, "capacidad": 10},
                       {"origen": "C", "destino": "Z2", "costo": 1, "capacidad": 10}]}
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertEqual(r.cobertura_global, 100)

    def test_costo_desempata_entre_rutas(self):
        d = minimo()
        d["centros"].append({"nombre": "C2", "capacidad_despacho": 1, "inventario": {"Agua": 1}})
        d["rutas"][0]["costo"] = 5
        d["rutas"].append({"origen": "C2", "destino": "Z", "costo": 1, "capacidad": 1})
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertEqual([(e["Centro"], e["Cantidad"]) for e in r.envios], [("C2", 1)])

    def test_objetivo_en_rango(self):
        d = {"prioridades": {"Alta": 1000, "Baja": 1}, "tipos_ayuda": [{"nombre": "Agua"}],
             "centros": [{"nombre": "C", "capacidad_despacho": 10, "inventario": {"Agua": 5}}],
             "zonas": [{"nombre": "Z1", "prioridad": "Alta", "demanda": {"Agua": 1}},
                       {"nombre": "Z2", "prioridad": "Baja", "demanda": {"Agua": 1}, "cobertura_minima": 1}],
             "rutas": [{"origen": "C", "destino": "Z2", "costo": 3, "capacidad": 10}]}
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertTrue(0 <= r.valor_objetivo <= 1)


class TestValidacion(unittest.TestCase):
    def assertError(self, d, fragmento):
        errores, _ = validador.validar(lector.desde_dict(d))
        self.assertTrue(any(fragmento in e for e in errores), errores)

    def test_tipos_incorrectos_no_lanzan_excepcion(self):
        base = datos("conceptual.json")
        for ruta, valor, fragmento in ((("centros", 0, "nombre"), [], "debe ser un texto"),
                                       (("zonas", 0, "prioridad"), [], "debe ser un texto"),
                                       (("rutas", 0, "origen"), [], "deben ser textos"),
                                       (("centros", 0, "capacidad_despacho"), 10 ** 400, "debe ser un número")):
            d = copy.deepcopy(base)
            d[ruta[0]][ruta[1]][ruta[2]] = valor
            with self.subTest(ruta=ruta):
                self.assertError(d, fragmento)

    def test_prioridad_sin_nombre(self):
        d = minimo()
        d["prioridades"][""] = 2
        self.assertError(d, "nombre vacío")

    def test_claves_repetidas_en_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = os.path.join(tmp, "dup.json")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write('{"prioridades": {"Crítica": 4000, "Crítica": 4}, "tipos_ayuda": [], '
                        '"centros": [], "zonas": [], "rutas": []}')
            with self.assertRaises(lector.ErrorCarga) as ctx:
                lector.cargar(ruta)
            self.assertIn("Clave repetida", str(ctx.exception))

    def test_relajado_tambien_valida(self):
        with self.assertRaises(servicio.ErrorValidacion):
            servicio.optimizar(lector.desde_dict(datos("datos_invalidos.json")), relajar=True)

    def test_minimo_indivisible_imposible_avisa(self):
        d = minimo()
        d["tipos_ayuda"][0]["indivisible"] = True
        d["centros"][0].update(capacidad_despacho=5, inventario={"Agua": 5})
        d["rutas"][0]["capacidad"] = 5
        d["zonas"][0].update(demanda={"Agua": 1.5}, cobertura_minima=1)
        _, avisos = validador.validar(lector.desde_dict(d))
        self.assertTrue(any("indivisible y exige al menos 2" in a for a in avisos), avisos)
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertEqual(r.estado, "Infactible")


class TestBranchAndBound(unittest.TestCase):
    def test_respeta_conflictos(self):
        d = datos("reducida_bb.json")
        d["zonas"].append({"nombre": "Sin ruta", "prioridad": "Crítica", "demanda": {"Kit familiar": 1},
                           "cobertura_minima": 1})
        bb = branch_and_bound(lector.desde_dict(d))
        self.assertIsNone(bb["incumbente"])
        self.assertIn("infactibilidad", bb["nodos"][0]["accion"])

    def test_reducida_coincide_con_software(self):
        esc = lector.desde_dict(datos("reducida_bb.json"))
        bb = branch_and_bound(esc)
        r, _ = servicio.optimizar(esc)
        self.assertAlmostEqual(bb["incumbente"]["Z"], r.valor_objetivo, places=6)
        self.assertEqual(len(bb["nodos"]), 7)


class TestColumnas(unittest.TestCase):
    def test_ayudas_con_nombres_de_columnas(self):
        d = minimo()
        d["tipos_ayuda"] = [{"nombre": "Centro"}, {"nombre": "Zona"}]
        d["centros"][0]["inventario"] = {"Centro": 1, "Zona": 1}
        d["centros"][0]["capacidad_despacho"] = 2
        d["rutas"][0]["capacidad"] = 2
        d["zonas"][0]["demanda"] = {"Centro": 1, "Zona": 1}
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertTrue(all(f["Centro"] == "C" for f in r.enviado_centro))
        self.assertTrue(all(f["Zona"] == "Z" for f in r.recibido_zona))


class TestGuardadoAtomico(unittest.TestCase):
    def test_fallo_no_destruye_archivo_anterior(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = os.path.join(tmp, "esc.json")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write("DATOS PREVIOS")
            with mock.patch("lector.json.dump", side_effect=OSError("disco lleno simulado")):
                with self.assertRaises(OSError):
                    lector.guardar(lector.desde_dict(minimo()), ruta)
            with open(ruta, encoding="utf-8") as f:
                self.assertEqual(f.read(), "DATOS PREVIOS")
            self.assertEqual(os.listdir(tmp), ["esc.json"])


class TestIndicadores(unittest.TestCase):
    def test_cobertura_global_desde_razones_exactas(self):
        r, _ = servicio.optimizar(lector.desde_dict(datos("reducida_bb.json")))
        self.assertTrue(math.isclose(r.cobertura_global, 100 * (4 / 5 + 5 / 6) / 2))


if __name__ == "__main__":
    unittest.main()
