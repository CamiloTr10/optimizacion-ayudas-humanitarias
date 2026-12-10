"""Punto de entrada: interfaz gráfica (por defecto) o resolución desde consola.

  python src/main.py                         -> abre la interfaz
  python src/main.py instancias/x.json --gui -> abre la interfaz con ese escenario
  python src/main.py instancias/x.json       -> resuelve en consola e imprime el resumen
"""
import argparse
import sys
from dataclasses import asdict

import servicio
from lector import cargar, escribir_json


def main():
    parser = argparse.ArgumentParser(description="Optimización de ayudas humanitarias - ADA II")
    parser.add_argument("escenario", nargs="?", help="JSON a resolver")
    parser.add_argument("--gui", action="store_true", help="Abrir la interfaz con el escenario cargado")
    parser.add_argument("--salida", help="Guardar el resultado completo en este archivo JSON")
    parser.add_argument("--relajado", action="store_true", help="Resolver la relajación lineal (sin integralidad)")
    parser.add_argument("--limite", type=float, default=60, help="Límite del solver en segundos (defecto: 60)")
    args = parser.parse_args()
    # Redirigida a archivo o tubería, Windows usa cp1252 y fallaría con «≤» o «—»
    for flujo in (sys.stdout, sys.stderr):
        flujo.reconfigure(encoding="utf-8")

    if not args.escenario or args.gui:
        from interfaz import Aplicacion
        Aplicacion(args.escenario).mainloop()
        return 0

    try:
        esc = cargar(args.escenario)
        res, _ = servicio.optimizar(esc, args.limite, relajar=args.relajado)
    except ValueError as exc:  # ErrorCarga y ErrorValidacion
        print(f"Error en los datos:\n{exc}", file=sys.stderr)
        return 1
    if args.salida:
        try:
            escribir_json(asdict(res), args.salida)
        except OSError as exc:
            print(f"No se pudo guardar {args.salida}: {exc}", file=sys.stderr)
            return 1
    print(f"Escenario: {res.escenario}\nEstado: {res.estado} ({res.mensaje})\nModelo: {res.tipo_modelo} | "
          f"{res.n_variables} variables ({res.n_enteras} enteras) | {res.n_restricciones} restricciones | {res.tiempo:.3f} s")
    if res.valor_objetivo is not None:
        print(f"Función objetivo C (cobertura ponderada): {res.valor_objetivo:.6f}\nCobertura global: {res.cobertura_global:.2f} % | "
              f"ponderada: {res.cobertura_ponderada:.2f} % | costo de transporte: {res.costo_total:,.2f}")
        for f in res.cobertura_zona:
            pct = "—" if f["Cobertura (%)"] is None else f"{f['Cobertura (%)']:6.2f} %"
            print(f"  {f['Zona']:<20} {f['Prioridad']:<8} {pct}")
    for a in res.avisos:
        print(f"Aviso: {a}")
    return 0 if res.valor_objetivo is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
