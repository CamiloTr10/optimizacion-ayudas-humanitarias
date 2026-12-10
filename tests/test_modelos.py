import json
import sys
import unittest
from dataclasses import asdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

from modelos import Escenario  # noqa: E402


class TestContrato(unittest.TestCase):
    def setUp(self):
        with open(RAIZ / "instancias" / "conceptual.json", encoding="utf-8") as f:
            self.datos = json.load(f)
        self.esc = Escenario.desde_dict(self.datos)

    def test_tamano_conceptual(self):
        self.assertEqual(
            (len(self.esc.centros), len(self.esc.zonas), len(self.esc.tipos_ayuda)), (3, 5, 4)
        )

    def test_hay_ruta_bloqueada_y_par_sin_ruta(self):
        self.assertTrue(any(not r.disponible for r in self.esc.rutas))
        pares = {(r.origen, r.destino) for r in self.esc.rutas}
        self.assertLess(len(pares), len(self.esc.centros) * len(self.esc.zonas))

    def test_demanda_supera_inventario_en_algun_tipo(self):
        for t in self.esc.tipos_ayuda:
            oferta = sum(c.inventario.get(t.nombre, 0) for c in self.esc.centros)
            demanda = sum(z.demanda.get(t.nombre, 0) for z in self.esc.zonas)
            if demanda > oferta:
                return
        self.fail("ningún tipo de ayuda tiene demanda > inventario")

    def test_referencias_consistentes(self):
        centros = {c.nombre for c in self.esc.centros}
        zonas = {z.nombre for z in self.esc.zonas}
        self.assertTrue(all(r.origen in centros and r.destino in zonas for r in self.esc.rutas))
        self.assertTrue(all(z.prioridad in self.esc.prioridades for z in self.esc.zonas))

    def test_ida_y_vuelta(self):
        self.assertEqual(Escenario.desde_dict(asdict(self.esc)), self.esc)


if __name__ == "__main__":
    unittest.main()
