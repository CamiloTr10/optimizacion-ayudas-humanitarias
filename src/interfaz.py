"""Interfaz gráfica (Tkinter): editar el escenario, optimizar y ver los resultados."""
import copy
import os
import queue
import tempfile
import threading
import tkinter as tk
from dataclasses import asdict
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import servicio
from lector import cargar, desde_dict, escribir_json, guardar
from modelos import Centro, Ruta, TipoAyuda, Zona
from validador import validar

TIEMPO_LIMITE = 60  # segundos para CBC
INSTANCIAS = Path(__file__).resolve().parent.parent / "instancias"

ETIQUETAS = {
    "nombre": "Nombre", "peso": "Peso de prioridad", "indivisible": "Ayuda indivisible",
    "peso_unitario": "Carga por unidad", "importancia": "Importancia de la ayuda",
    "capacidad_despacho": "Capacidad de despacho (carga)", "activo": "Centro activo",
    "inventario": "Inventario (unidades)", "reserva_minima": "Reserva mínima (unidades)",
    "prioridad": "Prioridad", "poblacion": "Población", "demanda": "Demanda (unidades)",
    "cobertura_minima": "Cobertura mínima (0 a 1)", "origen": "Centro de origen",
    "destino": "Zona de destino", "costo": "Costo por unidad", "capacidad": "Capacidad (carga)",
    "disponible": "Ruta disponible", "presupuesto_maximo": "Presupuesto de transporte (vacío = sin límite)",
}
SECCIONES = {"prioridades": "Prioridades", "tipos_ayuda": "Tipos de ayuda",
             "centros": "Centros", "zonas": "Zonas", "rutas": "Rutas"}
NUMERICOS = {"peso", "peso_unitario", "importancia", "capacidad_despacho", "cobertura_minima",
             "costo", "capacidad", "presupuesto_maximo"}


def escenario_vacio():
    return {"nombre": "Nuevo escenario", "presupuesto_maximo": None,
            "prioridades": {"Crítica": 4, "Alta": 3, "Media": 2, "Baja": 1},
            "tipos_ayuda": [], "centros": [], "zonas": [], "rutas": []}


def formato(valor):
    if valor is None:
        return "—"
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    if isinstance(valor, float):
        return f"{valor:,.4f}".rstrip("0").rstrip(".")  # solo presentación; los cálculos no se redondean
    if isinstance(valor, dict):
        return "; ".join(f"{k}: {formato(v)}" for k, v in valor.items() if v)
    return str(valor)


class Editor(tk.Toplevel):
    """Formulario genérico para crear/editar un registro (incluye un campo por tipo de ayuda)."""

    def __init__(self, padre, titulo, datos, tipos, opciones, aceptar):
        super().__init__(padre)
        self.title(titulo)
        self.transient(padre)
        self.geometry("620x590")
        self.aceptar = aceptar
        self.campos = {}
        contenedor = ttk.Frame(self)
        contenedor.pack(fill="both", expand=True, padx=12, pady=12)
        lienzo = tk.Canvas(contenedor, highlightthickness=0)
        barra = ttk.Scrollbar(contenedor, orient="vertical", command=lienzo.yview)
        lienzo.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        lienzo.pack(side="left", fill="both", expand=True)
        cuerpo = ttk.Frame(lienzo)
        ventana = lienzo.create_window((0, 0), window=cuerpo, anchor="nw")
        cuerpo.bind("<Configure>", lambda e: lienzo.configure(scrollregion=lienzo.bbox("all")))
        lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(ventana, width=e.width))
        cuerpo.columnconfigure(1, weight=1)
        fila = 0
        for clave, valor in datos.items():
            if isinstance(valor, dict):
                ttk.Label(cuerpo, text=ETIQUETAS[clave], font=("Segoe UI", 10, "bold")).grid(
                    row=fila, column=0, columnspan=2, sticky="w", pady=(12, 4))
                fila += 1
                if not tipos:
                    ttk.Label(cuerpo, text="(primero registre tipos de ayuda)").grid(row=fila, column=0, sticky="w")
                    fila += 1
                for ayuda in tipos:
                    self._campo(cuerpo, fila, (clave, ayuda), ayuda, valor.get(ayuda, 0), (), float)
                    fila += 1
            else:
                clase = (float if clave in NUMERICOS else int if clave == "poblacion"
                         else bool if isinstance(valor, bool) else str)
                self._campo(cuerpo, fila, (clave,), ETIQUETAS.get(clave, clave), valor, opciones.get(clave, ()), clase)
                fila += 1
        botones = ttk.Frame(self)
        botones.pack(fill="x", padx=12, pady=12)
        ttk.Button(botones, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(botones, text="Aceptar", command=self.guardar).pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.guardar())
        self.grab_set()

    def _campo(self, cuerpo, fila, ruta, etiqueta, valor, opciones, clase):
        ttk.Label(cuerpo, text=etiqueta).grid(row=fila, column=0, sticky="w", padx=(0, 12), pady=5)
        variable = tk.BooleanVar(value=valor) if clase is bool else tk.StringVar(value="" if valor is None else str(valor))
        if clase is bool:
            widget = ttk.Checkbutton(cuerpo, variable=variable)
        elif opciones:
            widget = ttk.Combobox(cuerpo, textvariable=variable, values=list(opciones), state="readonly")
        else:
            widget = ttk.Entry(cuerpo, textvariable=variable)
        widget.grid(row=fila, column=1, sticky="ew", pady=5)
        self.campos[ruta] = (variable, clase)

    def guardar(self):
        datos = {}
        try:
            for ruta, (variable, clase) in self.campos.items():
                valor = variable.get()
                if clase in (int, float):
                    if ruta == ("presupuesto_maximo",) and not valor.strip():
                        valor = None
                    else:
                        try:
                            numero = float(valor.replace(",", "."))
                            if clase is int and not numero.is_integer():
                                raise ValueError()
                            valor = int(numero) if clase is int or numero.is_integer() else numero
                        except (ValueError, OverflowError):
                            nombre = ruta[1] if len(ruta) == 2 else ETIQUETAS.get(ruta[0], ruta[0])
                            raise ValueError(f"{nombre}: escriba un número válido.") from None
                elif clase is str:
                    valor = valor.strip()
                    if not valor:
                        raise ValueError(f"{ETIQUETAS.get(ruta[0], ruta[0])}: campo obligatorio.")
                if len(ruta) == 2:
                    mapa = datos.setdefault(ruta[0], {})
                    if valor:  # las cantidades en 0 no se guardan (falta = 0)
                        mapa[ruta[1]] = valor
                else:
                    datos[ruta[0]] = valor
            self.aceptar(datos)
        except ValueError as exc:
            messagebox.showerror("Revise los datos", str(exc), parent=self)
            return
        self.destroy()


class Aplicacion(tk.Tk):
    def __init__(self, archivo=None):
        super().__init__()
        self.title("ADA II · Distribución de ayudas humanitarias")
        self.geometry("1200x800")
        self.minsize(900, 600)
        self.datos = escenario_vacio()
        self.modificado = False
        self.resultado = None
        self.modelo = None
        self.tablas = {}
        self.cola = queue.Queue()
        self.ocupado = False
        self.protocol("WM_DELETE_WINDOW", self.cerrar)
        barra = ttk.Frame(self, padding=10)
        barra.pack(fill="x")
        for texto, accion in (("Nuevo", self.nuevo), ("Cargar JSON", self.cargar), ("Guardar JSON", self.guardar),
                              ("Parámetros", self.parametros), ("Validar", self.validar),
                              ("▶ Optimizar", self.optimizar), ("Ver modelo", self.ver_modelo),
                              ("Exportar resultados", self.exportar)):
            ttk.Button(barra, text=texto, command=accion).pack(side="left", padx=3)
        self.estado = tk.StringVar(value="Cargue un escenario (Cargar JSON) o regístrelo: tipos de ayuda, centros, zonas y rutas.")
        ttk.Label(self, textvariable=self.estado, padding=(12, 4)).pack(fill="x")
        self.pestanas = ttk.Notebook(self)
        self.pestanas.pack(fill="both", expand=True, padx=12, pady=8)
        for seccion, titulo in SECCIONES.items():
            marco = ttk.Frame(self.pestanas, padding=8)
            self.pestanas.add(marco, text=titulo)
            controles = ttk.Frame(marco)
            controles.pack(fill="x", pady=(0, 8))
            for texto, accion in (("Crear", lambda s=seccion: self.editar(s, True)),
                                  ("Editar selección", lambda s=seccion: self.editar(s)),
                                  ("Eliminar selección", lambda s=seccion: self.eliminar(s))):
                ttk.Button(controles, text=texto, command=accion).pack(side="left", padx=3)
            if seccion == "rutas":
                ttk.Button(controles, text="Bloquear / habilitar selección", command=self.alternar_ruta).pack(side="left", padx=3)
            self.tablas[seccion] = self.tabla(marco, [])
            self.tablas[seccion].bind("<Double-1>", lambda e, s=seccion: self.editar(s))
        self.salida = ttk.Frame(self.pestanas, padding=8)
        self.pestanas.add(self.salida, text="Resultados")
        ttk.Label(self.salida, text="Ejecute la optimización para consultar la distribución.").pack()
        self.refrescar()
        self.after(150, self.recibir)
        if archivo:
            self.abrir(archivo)

    # ---------- tablas de edición ----------
    @staticmethod
    def tabla(padre, columnas):
        marco = ttk.Frame(padre)
        marco.pack(fill="both", expand=True)
        tabla = ttk.Treeview(marco, columns=columnas, show="headings", selectmode="browse")
        vertical = ttk.Scrollbar(marco, orient="vertical", command=tabla.yview)
        horizontal = ttk.Scrollbar(marco, orient="horizontal", command=tabla.xview)
        tabla.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tabla.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        marco.rowconfigure(0, weight=1)
        marco.columnconfigure(0, weight=1)
        for columna in columnas:
            tabla.heading(columna, text=ETIQUETAS.get(columna, columna))
            tabla.column(columna, width=140, minwidth=80)
        return tabla

    def filas(self, seccion):
        if seccion == "prioridades":
            return [dict(nombre=n, peso=p) for n, p in self.datos[seccion].items()]
        return self.datos[seccion]

    def plantilla(self, seccion):
        return {"prioridades": dict(nombre="", peso=1),
                "tipos_ayuda": asdict(TipoAyuda("")), "centros": asdict(Centro("", 0)),
                "zonas": asdict(Zona("", next(iter(self.datos["prioridades"]), ""))),
                "rutas": asdict(Ruta(next((c["nombre"] for c in self.datos["centros"]), ""),
                                     next((z["nombre"] for z in self.datos["zonas"]), ""), 0, 0))}[seccion]

    def refrescar(self):
        for seccion, tabla in self.tablas.items():
            tabla.delete(*tabla.get_children())
            columnas = list(self.plantilla(seccion))
            tabla.configure(columns=columnas)
            for columna in columnas:
                tabla.heading(columna, text=ETIQUETAS[columna])
                tabla.column(columna, width=260 if columna in ("inventario", "demanda") else 140, minwidth=80)
            for i, fila in enumerate(self.filas(seccion)):
                tabla.insert("", "end", iid=str(i), values=[formato(fila.get(c)) for c in columnas])

    def marcar(self):
        self.modificado = True
        self.resultado = self.modelo = None
        self.estado.set("Escenario modificado. Valide y optimice para actualizar los resultados.")
        for widget in self.salida.winfo_children():
            widget.destroy()
        ttk.Label(self.salida, text="Los datos cambiaron. Ejecute la optimización.").pack()
        self.refrescar()

    def seleccion(self, seccion):
        seleccion = self.tablas[seccion].selection()
        if not seleccion:
            messagebox.showinfo("Seleccione una fila", "Seleccione el registro en la tabla.", parent=self)
            return None
        return int(seleccion[0])

    def editar(self, seccion, nuevo=False):
        if self.ocupado:
            return
        indice = None if nuevo else self.seleccion(seccion)
        if not nuevo and indice is None:
            return
        anterior = self.plantilla(seccion) if nuevo else copy.deepcopy(self.filas(seccion)[indice])
        opciones = {"prioridad": list(self.datos["prioridades"]),
                    "origen": [c["nombre"] for c in self.datos["centros"]],
                    "destino": [z["nombre"] for z in self.datos["zonas"]]}

        def aceptar(registro):
            if seccion != "rutas" and any(f["nombre"] == registro["nombre"]
                                          for i, f in enumerate(self.filas(seccion)) if i != indice):
                raise ValueError("Ya existe un registro con ese nombre.")
            if seccion == "rutas" and any((r["origen"], r["destino"]) == (registro["origen"], registro["destino"])
                                          for i, r in enumerate(self.datos["rutas"]) if i != indice):
                raise ValueError("Ya existe una ruta entre ese centro y esa zona.")
            if seccion == "prioridades":
                if registro["peso"] <= 0:
                    raise ValueError("El peso debe ser mayor que cero.")
                if not nuevo:
                    del self.datos[seccion][anterior["nombre"]]
                self.datos[seccion][registro["nombre"]] = registro["peso"]
            elif nuevo:
                self.datos[seccion].append(registro)
            else:
                self.datos[seccion][indice] = registro
            if not nuevo and "nombre" in anterior and registro["nombre"] != anterior["nombre"]:
                self.renombrar_referencias(seccion, anterior["nombre"], registro["nombre"])
            self.marcar()

        Editor(self, SECCIONES[seccion], anterior, [t["nombre"] for t in self.datos["tipos_ayuda"]], opciones, aceptar)

    def renombrar_referencias(self, seccion, viejo, nuevo):
        if seccion == "prioridades":
            for zona in self.datos["zonas"]:
                if zona["prioridad"] == viejo:
                    zona["prioridad"] = nuevo
        elif seccion == "tipos_ayuda":
            for grupo, campos in (("centros", ("inventario", "reserva_minima")), ("zonas", ("demanda",))):
                for registro in self.datos[grupo]:
                    for campo in campos:
                        mapa = registro.get(campo, {})
                        if viejo in mapa:
                            mapa[nuevo] = mapa.pop(viejo)
        elif seccion in ("centros", "zonas"):
            clave = "origen" if seccion == "centros" else "destino"
            for ruta in self.datos["rutas"]:
                if ruta[clave] == viejo:
                    ruta[clave] = nuevo

    def eliminar(self, seccion):
        if self.ocupado:
            return
        indice = self.seleccion(seccion)
        if indice is None:
            return
        nombre = self.filas(seccion)[indice].get("nombre")
        usado = ((seccion == "prioridades" and any(z["prioridad"] == nombre for z in self.datos["zonas"]))
                 or (seccion == "centros" and any(r["origen"] == nombre for r in self.datos["rutas"]))
                 or (seccion == "zonas" and any(r["destino"] == nombre for r in self.datos["rutas"]))
                 or (seccion == "tipos_ayuda" and any(nombre in item.get(campo, {}) for grupo, campos in
                     (("centros", ("inventario", "reserva_minima")), ("zonas", ("demanda",)))
                     for item in self.datos[grupo] for campo in campos)))
        if usado:
            messagebox.showerror("Registro en uso", "Primero elimine las rutas, zonas o cantidades que lo referencian.", parent=self)
            return
        if messagebox.askyesno("Eliminar", "¿Eliminar el registro seleccionado?", parent=self):
            if seccion == "prioridades":
                del self.datos[seccion][nombre]
            else:
                self.datos[seccion].pop(indice)
            self.marcar()

    def alternar_ruta(self):
        indice = self.seleccion("rutas")
        if indice is not None and not self.ocupado:
            ruta = self.datos["rutas"][indice]
            ruta["disponible"] = not ruta["disponible"]
            self.marcar()
            self.tablas["rutas"].selection_set(str(indice))

    def parametros(self):
        if self.ocupado:
            return
        claves = ("nombre", "presupuesto_maximo")

        def aceptar(datos):
            if datos["presupuesto_maximo"] is not None and datos["presupuesto_maximo"] < 0:
                raise ValueError("El presupuesto debe ser ≥ 0.")
            self.datos.update(datos)
            self.marcar()
        Editor(self, "Parámetros del escenario", {k: self.datos.get(k) for k in claves}, [], {}, aceptar)

    # ---------- archivos ----------
    def descartar(self):
        return not self.modificado or messagebox.askyesno(
            "Cambios sin guardar", "Hay cambios sin guardar. ¿Desea descartarlos?", parent=self)

    def nuevo(self):
        if not self.ocupado and self.descartar():
            self.datos = escenario_vacio()
            self.marcar()
            self.modificado = False

    def cargar(self):
        if self.ocupado or not self.descartar():
            return
        ruta = filedialog.askopenfilename(parent=self, initialdir=str(INSTANCIAS), filetypes=[("Escenarios JSON", "*.json")])
        if ruta:
            self.abrir(ruta)

    def abrir(self, ruta):
        try:
            escenario = cargar(ruta)
        except ValueError as exc:
            messagebox.showerror("No se pudo cargar", str(exc), parent=self)
            return
        self.datos = asdict(escenario)
        self.marcar()
        self.modificado = False
        self.estado.set(f"Cargado: {escenario.nombre or Path(ruta).name}. Pulse «▶ Optimizar».")

    def guardar(self):
        try:
            escenario = desde_dict(copy.deepcopy(self.datos))
            ruta = filedialog.asksaveasfilename(parent=self, initialdir=str(INSTANCIAS), defaultextension=".json",
                                                filetypes=[("JSON", "*.json")])
            if ruta:
                guardar(escenario, ruta)
                self.modificado = False
                self.estado.set(f"Guardado: {ruta}")
        except (ValueError, OSError) as exc:
            messagebox.showerror("No se pudo guardar", str(exc), parent=self)

    # ---------- validación y optimización ----------
    def escenario(self):
        """Escenario validado; lanza ValueError con todos los errores encontrados."""
        escenario = desde_dict(copy.deepcopy(self.datos))
        errores, avisos = validar(escenario)
        if errores:
            raise ValueError("Se encontraron errores:\n\n• " + "\n• ".join(errores))
        return escenario, avisos

    def validar(self):
        try:
            _, avisos = self.escenario()
            messagebox.showinfo("Validación", "Datos válidos." + ("\n\nAvisos:\n• " + "\n• ".join(avisos) if avisos else ""), parent=self)
        except Exception as exc:  # borde con el usuario: cualquier error se muestra como mensaje
            messagebox.showerror("Revise el escenario", str(exc), parent=self)

    def optimizar(self):
        if self.ocupado:
            return
        try:
            escenario, _ = self.escenario()
        except Exception as exc:  # borde con el usuario: cualquier error se muestra como mensaje
            messagebox.showerror("Revise el escenario", str(exc), parent=self)
            return
        self.ocupado = True
        self.config(cursor="watch")
        self.estado.set(f"Optimizando con CBC (límite de {TIEMPO_LIMITE} s)…")

        def trabajo():
            try:
                self.cola.put((True, servicio.optimizar(escenario, TIEMPO_LIMITE)))
            except Exception as exc:  # se muestra al usuario en el hilo de la interfaz
                self.cola.put((False, str(exc)))
        threading.Thread(target=trabajo, daemon=True).start()

    def recibir(self):
        try:
            correcto, valor = self.cola.get_nowait()
        except queue.Empty:
            pass
        else:
            self.ocupado = False
            self.config(cursor="")
            if correcto:
                self.resultado, self.modelo = valor
                self.mostrar_resultados()
            else:
                self.estado.set("No se pudo completar la optimización.")
                messagebox.showerror("Error al optimizar", valor, parent=self)
        self.after(150, self.recibir)

    # ---------- resultados ----------
    def mostrar_resultados(self):
        for widget in self.salida.winfo_children():
            widget.destroy()
        r = self.resultado
        self.estado.set(f"{r.estado} · {r.tipo_modelo} · {r.n_variables} variables ({r.n_enteras} enteras) · "
                        f"{r.n_restricciones} restricciones · {r.tiempo:.3f} s")
        con_solucion = r.valor_objetivo is not None
        kpis = ttk.Frame(self.salida)
        kpis.pack(fill="x")
        indicadores = [("Estado", r.estado), ("Tipo de modelo", r.tipo_modelo),
                       ("Variables / enteras", f"{r.n_variables} / {r.n_enteras}"),
                       ("Restricciones", r.n_restricciones), ("Tiempo (s)", f"{r.tiempo:.3f}")]
        if con_solucion:
            indicadores += [("Objetivo C (fase 1)", f"{r.valor_objetivo:.6f}"),
                            ("Cobertura global", f"{r.cobertura_global:.2f} %"),
                            ("Cobertura ponderada", f"{r.cobertura_ponderada:.2f} %"),
                            ("Costo de transporte", f"{r.costo_total:,.2f}"),
                            ("Pares zona–ayuda al 100 %",
                             f"{sum(f['No atendida'] <= 0 for f in r.demanda)} / {len(r.demanda)}")]
        for i, (titulo, valor) in enumerate(indicadores):
            caja = ttk.Frame(kpis, padding=(10, 4), relief="groove")
            caja.grid(row=i // 5, column=i % 5, sticky="nsew", padx=3, pady=3)
            ttk.Label(caja, text=titulo, foreground="#555").pack(anchor="w")
            ttk.Label(caja, text=str(valor), font=("Segoe UI", 12, "bold")).pack(anchor="w")
        for c in range(5):
            kpis.columnconfigure(c, weight=1)
        ttk.Label(self.salida, text=r.mensaje, wraplength=1100).pack(anchor="w", pady=(6, 0))
        if r.avisos:
            ttk.Label(self.salida, text="Avisos: " + " · ".join(r.avisos), wraplength=1100, foreground="#8a5a00").pack(anchor="w")
        if not con_solucion:
            self.pestanas.select(self.salida)
            return
        ttk.Label(self.salida, text="Cobertura global = promedio de (atendido/demanda) en los pares zona–ayuda con demanda. "
                  "Ponderada = mismo promedio pesado por prioridad × importancia (lo que maximiza la fase 1); "
                  "la fase 2 minimiza el costo sin reducir lo atendido en ningún par (el mensaje indica si se aceptó).",
                  foreground="#555").pack(anchor="w", pady=4)
        hojas = ttk.Notebook(self.salida)
        hojas.pack(fill="both", expand=True)
        graf = ttk.Frame(hojas)
        hojas.add(graf, text="Gráficas")
        self._barras(graf, "Cobertura por zona (%)", [(f["Zona"], f["Cobertura (%)"]) for f in r.cobertura_zona])
        self._barras(graf, "Cobertura por tipo de ayuda (%)", [(f["Tipo de ayuda"], f["Cobertura (%)"]) for f in r.cobertura_tipo])
        for filas, titulo in ((r.cobertura_zona, "Cobertura por zona"), (r.cobertura_tipo, "Cobertura por ayuda"),
                              (r.demanda, "Demanda atendida / no atendida"), (r.envios, "Envíos"),
                              (r.despacho_centro, "Despacho por centro"), (r.enviado_centro, "Enviado por centro"),
                              (r.recibido_zona, "Recibido por zona"),
                              (r.rutas_usadas, "Rutas utilizadas"), (r.inventario_restante, "Inventario restante")):
            marco = ttk.Frame(hojas)
            hojas.add(marco, text=titulo)
            columnas = list(filas[0]) if filas else []
            tabla = self.tabla(marco, columnas)
            for fila in filas:
                tabla.insert("", "end", values=[formato(fila[c]) for c in columnas])
        self.pestanas.select(self.salida)

    @staticmethod
    def _barras(padre, titulo, datos):
        marco = ttk.Frame(padre, padding=6)
        marco.pack(side="left", fill="both", expand=True)
        ttk.Label(marco, text=titulo, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        lienzo = tk.Canvas(marco, background="white", highlightthickness=0)
        barra = ttk.Scrollbar(marco, orient="vertical", command=lienzo.yview)
        lienzo.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        lienzo.pack(fill="both", expand=True)

        def dibujar(_=None):
            lienzo.delete("all")
            ancho = max(lienzo.winfo_width(), 300)
            x0, x1 = 170, ancho - 60
            for i, (nombre, pct) in enumerate(datos):
                y = 8 + i * 24
                p = pct or 0
                color = "#2e7d32" if p >= 80 else "#ef6c00" if p >= 50 else "#c62828"
                lienzo.create_text(x0 - 8, y + 9, text=nombre[:24], anchor="e", font=("Segoe UI", 9))
                lienzo.create_rectangle(x0, y + 2, x1, y + 16, fill="#eeeeee", outline="")
                lienzo.create_rectangle(x0, y + 2, x0 + (x1 - x0) * p / 100, y + 16, fill=color, outline="")
                lienzo.create_text(x1 + 6, y + 9, text="—" if pct is None else f"{p:.1f}%", anchor="w", font=("Segoe UI", 9))
            lienzo.configure(scrollregion=(0, 0, ancho, 16 + len(datos) * 24))
        lienzo.bind("<Configure>", dibujar)

    def ver_modelo(self):
        """Muestra el modelo exactamente como se entrega al solver (formato LP) y la leyenda de nombres."""
        if self.modelo is None:
            messagebox.showinfo("Sin modelo", "Primero ejecute la optimización.", parent=self)
            return
        fd, ruta = tempfile.mkstemp(suffix=".lp")
        os.close(fd)
        try:
            self.modelo.problema.writeLP(ruta)
            with open(ruta, encoding="utf-8", errors="replace") as f:
                texto = f.read()
        finally:
            os.remove(ruta)
        leyenda = "\n".join(f"{k}: {v}" for k, v in self.modelo.leyenda.items())
        ventana = tk.Toplevel(self)
        ventana.title(f"Modelo {self.modelo.tipo} entregado al solver")
        ventana.geometry("900x650")
        caja = tk.Text(ventana, wrap="none", font=("Consolas", 9))
        caja.insert("1.0", "LEYENDA\n" + leyenda + "\n\nMODELO (formato LP)\n" + texto)
        caja.configure(state="disabled")
        sy = ttk.Scrollbar(ventana, orient="vertical", command=caja.yview)
        caja.configure(yscrollcommand=sy.set)
        sy.pack(side="right", fill="y")
        caja.pack(fill="both", expand=True)

    def exportar(self):
        if self.resultado is None:
            messagebox.showinfo("Sin resultados", "Primero ejecute la optimización.", parent=self)
            return
        ruta = filedialog.asksaveasfilename(parent=self, defaultextension=".json", filetypes=[("JSON", "*.json")])
        if ruta:
            try:
                escribir_json(asdict(self.resultado), ruta)
                self.estado.set(f"Resultados exportados: {ruta}")
            except OSError as exc:
                messagebox.showerror("No se pudo exportar", str(exc), parent=self)

    def cerrar(self):
        if self.ocupado:
            messagebox.showinfo("Optimización en curso", "Espere a que finalice la optimización antes de cerrar.", parent=self)
        elif self.descartar():
            self.destroy()
