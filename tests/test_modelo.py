"""Pruebas del flujo completo: validación, construcción, solver e interpretación."""
import copy
import json
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

import lector  # noqa: E402
import servicio  # noqa: E402
import validador  # noqa: E402


def datos(nombre):
    with open(RAIZ / "instancias" / nombre, encoding="utf-8") as f:
        return json.load(f)


class TestOptimo(unittest.TestCase):
    def test_reducida_optimo_conocido(self):
        # Calculado a mano en el informe (Branch and Bound): x_A1 = 4, x_A2 = 2, x_B2 = 3, C = 73/90
        r, _ = servicio.optimizar(lector.desde_dict(datos("reducida_bb.json")))
        self.assertEqual(r.estado, "Óptima")
        self.assertEqual(r.tipo_modelo, "ILP")
        self.assertAlmostEqual(r.valor_objetivo, 73 / 90, places=6)
        self.assertEqual({(e["Centro"], e["Zona"]): e["Cantidad"] for e in r.envios},
                         {("Centro A", "Zona 1"): 4, ("Centro A", "Zona 2"): 2, ("Centro B", "Zona 2"): 3})

    def test_relajacion_es_cota_superior(self):
        import constructor
        import solver
        esc = lector.desde_dict(datos("reducida_bb.json"))
        lp = solver.resolver(constructor.construir(esc, relajar=True))
        self.assertAlmostEqual(lp.valor_objetivo, 13 / 15, places=6)
        self.assertGreater(lp.valor_objetivo, 73 / 90)


class TestRestricciones(unittest.TestCase):
    def setUp(self):
        self.d = datos("conceptual.json")
        self.esc = lector.desde_dict(self.d)
        self.r, _ = servicio.optimizar(self.esc)

    def test_ruta_bloqueada_no_se_usa(self):
        bloqueadas = {(x["origen"], x["destino"]) for x in self.d["rutas"] if not x["disponible"]}
        self.assertFalse(any((e["Centro"], e["Zona"]) in bloqueadas for e in self.r.envios))

    def test_capacidades_inventario_y_demanda(self):
        for f in self.r.rutas_usadas:
            self.assertLessEqual(f["Carga"], f["Capacidad"] + 1e-6)
        for f in self.r.despacho_centro:
            self.assertLessEqual(f["Carga despachada"], f["Capacidad despacho"] + 1e-6)
        for f in self.r.inventario_restante:
            self.assertGreaterEqual(f["Restante"], f["Reserva mínima"] - 1e-6)
        for f in self.r.demanda:
            self.assertLessEqual(f["Atendida"], f["Demanda"] + 1e-6)
            self.assertGreaterEqual(f["Atendida"], 0)

    def test_indivisibles_enteros(self):
        indiv = {t["nombre"] for t in self.d["tipos_ayuda"] if t["indivisible"]}
        for e in self.r.envios:
            if e["Tipo de ayuda"] in indiv:
                self.assertEqual(e["Cantidad"], int(e["Cantidad"]))

    def test_cobertura_minima_y_prioridad(self):
        cob = {f["Zona"]: f["Cobertura (%)"] for f in self.r.cobertura_zona}
        self.assertGreaterEqual(min(f["Cobertura (%)"] for f in self.r.demanda if f["Zona"] == "Zona 1"), 50)
        self.assertGreater(cob["Zona 1"], cob["Zona 5"])  # crítica por encima de baja

    def test_centro_inactivo_no_despacha(self):
        d = copy.deepcopy(self.d)
        d["centros"][0]["activo"] = False
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertFalse(any(e["Centro"] == "Centro Norte" for e in r.envios))

    def test_presupuesto(self):
        d = copy.deepcopy(self.d)
        d["presupuesto_maximo"] = 5000
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertLessEqual(r.costo_total, 5000 + 1e-6)
        self.assertLess(r.cobertura_global, self.r.cobertura_global)


class TestCasosBorde(unittest.TestCase):
    def test_infactible_por_cobertura_minima(self):
        r, _ = servicio.optimizar(lector.desde_dict(datos("infactible.json")))
        self.assertEqual(r.estado, "Infactible")
        self.assertIn("cobertura mínima", r.mensaje)

    def test_sin_rutas_utilizables(self):
        d = datos("reducida_bb.json")
        for ruta in d["rutas"]:
            ruta["disponible"] = False
        r, _ = servicio.optimizar(lector.desde_dict(d))
        self.assertEqual((r.estado, r.n_variables, r.cobertura_global), ("Óptima", 0, 0))

    def test_datos_invalidos_reportados(self):
        esc = lector.desde_dict(datos("datos_invalidos.json"))
        errores, _ = validador.validar(esc)
        texto = "\n".join(errores)
        for fragmento in ("inventario de 'Agua'", "prioridad 'Urgentísima'", "'Zona X' no existe", "repetido"):
            self.assertIn(fragmento, texto)
        with self.assertRaises(servicio.ErrorValidacion):
            servicio.optimizar(esc)

    def test_estructura_json_invalida(self):
        with self.assertRaises(lector.ErrorCarga) as ctx:
            lector.desde_dict({"prioridades": {}, "tipos_ayuda": [{"nombre": "A", "color": 1}],
                               "centros": [], "zonas": [], "rutas": [{"origen": "C"}]})
        msg = str(ctx.exception)
        self.assertIn("campo desconocido 'color'", msg)
        self.assertIn("falta el campo obligatorio 'destino'", msg)


if __name__ == "__main__":
    unittest.main()
