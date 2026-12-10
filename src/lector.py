"""Entrada de datos: lee y guarda escenarios en JSON con mensajes de error comprensibles."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import MISSING, asdict, fields

from modelos import Centro, Escenario, Ruta, TipoAyuda, Zona


class ErrorCarga(ValueError):
    """Error de estructura o formato del archivo (el mensaje está pensado para el usuario)."""


_SECCIONES = {"tipos_ayuda": TipoAyuda, "centros": Centro, "zonas": Zona, "rutas": Ruta}
_RAIZ = set(_SECCIONES) | {"prioridades", "nombre", "presupuesto_maximo"}


def _verificar_estructura(d) -> None:
    if not isinstance(d, dict):
        raise ErrorCarga("El archivo debe contener un objeto JSON en la raíz: { ... }.")
    errores = [f"Clave desconocida en la raíz del archivo: '{k}'." for k in sorted(d.keys() - _RAIZ)]
    if not isinstance(d.get("prioridades"), dict):
        errores.append("Falta 'prioridades' o no es un objeto de la forma {\"Crítica\": 4, ...}.")
    for seccion, cls in _SECCIONES.items():
        filas = d.get(seccion)
        if not isinstance(filas, list):
            errores.append(f"Falta la sección '{seccion}' o no es una lista [ ... ].")
            continue
        campos = {f.name for f in fields(cls)}
        obligatorios = {f.name for f in fields(cls) if f.default is MISSING and f.default_factory is MISSING}
        for i, fila in enumerate(filas, 1):
            if not isinstance(fila, dict):
                errores.append(f"{seccion}, elemento {i}: debe ser un objeto {{ ... }}.")
                continue
            donde = f"{seccion}, elemento {i}" + (f" ('{fila['nombre']}')" if "nombre" in fila else "")
            errores += [f"{donde}: falta el campo obligatorio '{k}'." for k in sorted(obligatorios - fila.keys())]
            errores += [f"{donde}: campo desconocido '{k}'." for k in sorted(fila.keys() - campos)]
    if errores:
        raise ErrorCarga("\n".join(errores))


def _sin_duplicados(pares):
    """json.load sobrescribe en silencio las claves repetidas; aquí se rechazan."""
    d = {}
    for k, v in pares:
        if k in d:
            raise ErrorCarga(f"Clave repetida en el JSON: '{k}' (el segundo valor ocultaría al primero).")
        d[k] = v
    return d


def desde_dict(d) -> Escenario:
    _verificar_estructura(d)
    return Escenario.desde_dict(d)


def cargar(ruta) -> Escenario:
    try:
        with open(ruta, encoding="utf-8-sig") as f:  # -sig: acepta archivos guardados con BOM (Bloc de notas)
            d = json.load(f, object_pairs_hook=_sin_duplicados)
    except FileNotFoundError:
        raise ErrorCarga(f"No existe el archivo: {ruta}") from None
    except UnicodeDecodeError:
        raise ErrorCarga("El archivo no está codificado en UTF-8.") from None
    except json.JSONDecodeError as e:
        raise ErrorCarga(f"JSON mal formado en la línea {e.lineno}, columna {e.colno}: {e.msg}.") from None
    return desde_dict(d)


def escribir_json(datos, ruta) -> None:
    """Escritura atómica: si falla a mitad de camino, el archivo anterior queda intacto."""
    carpeta = os.path.dirname(os.path.abspath(ruta))
    fd, tmp = tempfile.mkstemp(suffix=".tmp", dir=carpeta)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ruta)
    except BaseException:
        os.remove(tmp)
        raise


def guardar(esc: Escenario, ruta) -> None:
    escribir_json(asdict(esc), ruta)
