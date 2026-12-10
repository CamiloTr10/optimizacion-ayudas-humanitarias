"""Pruebas numéricas: aceptación de la fase 2, residuos, magnitudes extremas y leyenda del modelo."""
import sys
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

import constructor  # noqa: E402
import lector  # noqa: E402
import servicio  # noqa: E402
import solver  # noqa: E402


def escenario(d=1, inv=1, cap=1, reserva=0, indiv=False, minimo=0, presupuesto=None, w=1, alfa=1):
    return {"prioridades": {"P": w}, "presupuesto_maximo": presupuesto,
            "tipos_ayuda": [{"nombre": "Agua", "indivisible": indiv, "importancia": alfa}],
            "centros": [{"nombre": "C", "capacidad_despacho": cap, "inventario": {"Agua": inv},
                         "reserva_minima": {"Agua": reserva}}],
            "zonas": [{"nombre": "Z", "prioridad": "P", "demanda": {"Agua": d}, "cobertura_minima": minimo}],
            "rutas": [{"origen": "C", "destino": "Z", "costo": 1, "capacidad": cap}]}


def dos_centros():
    """Una zona con demanda 1 y dos centros: C1 por ruta de costo 1 y C2 por ruta de costo 100."""
    return {"prioridades": {"P": 1}, "tipos_ayuda": [{"nombre": "Agua"}],
            "centros": [{"nombre": n, "capacidad_despacho": 1, "inventario": {"Agua": 1}} for n in ("C1", "C2")],
            "zonas": [{"nombre": "Z", "prioridad": "P", "demanda": {"Agua": 1}}],
            "rutas": [{"origen": "C1", "destino": "Z", "costo": 1, "capacidad": 1},
                      {"origen": "C2", "destino": "Z", "costo": 100, "capacidad": 1}]}


def optimizar(d):
    return servicio.optimizar(lector.desde_dict(d))


def cbc_simulado(modelo, *planes):
    """Sustituye a CBC: la llamada i asigna planes[i] = (estado, {centro: valor}) a las variables."""
    llamadas = iter(planes)

    def ejecutar(prob, tiempo_limite, tolerancia):
        estado, plan = next(llamadas)
        for (c, _, _), v in modelo.x.items():
            v.varValue = plan.get(c, 0.0)
        return estado, 0.0, 0
    return mock.patch.object(solver, "_ejecutar", side_effect=ejecutar)


class TestAceptacionFase2(unittest.TestCase):
    def test_demanda_diminuta_conserva_cobertura(self):
        for minimo, presupuesto in ((1, 1), (0, None)):
            r, _ = optimizar(escenario(d=1e-8, minimo=minimo, presupuesto=presupuesto))
            self.assertEqual(r.estado, "Óptima")
            self.assertGreater(r.cobertura_global, 99.99)

    def test_fase2_que_pierde_cobertura_se_descarta(self):
        m = constructor.construir(lector.desde_dict(dos_centros()))
        with cbc_simulado(m, ("Óptima", {"C1": 1}), ("Óptima", {})):
            s = solver.resolver(m)
        self.assertAlmostEqual(s.valor_objetivo, 1.0)
        self.assertIn("se descarta", s.mensaje)

    def test_fase2_mas_cara_se_descarta_y_modelo_queda_coherente(self):
        m = constructor.construir(lector.desde_dict(dos_centros()))
        with cbc_simulado(m, ("Óptima", {"C1": 1}), ("Factible (límite de tiempo)", {"C2": 1})):
            s = solver.resolver(m)
        self.assertEqual(s.valores[("C1", "Z", "Agua")], 1)
        self.assertIn("más que la fase 1", s.mensaje)
        self.assertNotIn("brecha ≤ 0.1%", s.mensaje)
        self.assertEqual({k: v.varValue for k, v in m.x.items()}, s.valores)

    def test_fase2_limitada_mas_barata_no_anuncia_brecha(self):
        m = constructor.construir(lector.desde_dict(dos_centros()))
        with cbc_simulado(m, ("Óptima", {"C2": 1}), ("Factible (límite de tiempo)", {"C1": 1})):
            s = solver.resolver(m)
        self.assertEqual(s.valores[("C1", "Z", "Agua")], 1)
        self.assertIn("sin brecha demostrada", s.mensaje)


class TestResiduos(unittest.TestCase):
    def test_reserva_de_una_unidad_no_desaparece(self):
        for indiv in (False, True):
            r, _ = optimizar(escenario(d=10**6, inv=10**6, cap=10**6, reserva=1, indiv=indiv))
            self.assertEqual(r.demanda[0]["No atendida"], 1)
            self.assertEqual(r.inventario_restante[0]["Restante"], 1)
            self.assertEqual(r.cobertura_zona[0]["Tipos cubiertos al 100 %"], "0/1")

    def test_solucion_que_excede_inventario_no_se_publica(self):
        d = escenario(d=999999999, inv=999999999, cap=10**12, indiv=True)
        m = constructor.construir(lector.desde_dict(d))
        self.assertTrue(solver.verificar(m, {("C", "Z", "Agua"): 1e9}))
        self.assertFalse(solver.verificar(m, {("C", "Z", "Agua"): 999999999}))
        with cbc_simulado(m, ("Óptima", {"C": 1e9})):
            s = solver.resolver(m)
        self.assertEqual(s.estado, solver.INVALIDA)
        self.assertIsNone(s.valor_objetivo)


class TestMagnitudes(unittest.TestCase):
    def test_nombre_no_texto_en_ayuda_indivisible(self):
        for nombre in ([], {}):
            d = escenario()
            d["tipos_ayuda"] = [{"nombre": nombre, "indivisible": True}]
            with self.assertRaises(servicio.ErrorValidacion):
                optimizar(d)

    def test_pesos_e_importancias_extremos(self):
        for w, alfa in ((1e-200, 1e-200), (1e200, 1e200), (1, 1e-300)):
            r, _ = optimizar(escenario(w=w, alfa=alfa))
            self.assertAlmostEqual(r.cobertura_global, 100)

    def test_coeficientes_no_representables_se_rechazan(self):
        d = escenario(d=1e15, inv=1e15, cap=1e15)
        d["tipos_ayuda"].append({"nombre": "Kit", "importancia": 1e-300})
        d["zonas"][0]["demanda"]["Kit"] = 1e15
        with self.assertRaises(servicio.ErrorValidacion):
            optimizar(d)

    def test_cantidades_fuera_de_rango_se_rechazan(self):
        with self.assertRaises(servicio.ErrorValidacion):
            optimizar(escenario(d=1e100, inv=1e100, cap=1e100))


class TestLeyenda(unittest.TestCase):
    def test_leyenda_describe_pisos_por_par(self):
        m = constructor.construir(lector.desde_dict(escenario()))
        self.assertIn("cada par", m.leyenda["fase 2"])


if __name__ == "__main__":
    unittest.main()
