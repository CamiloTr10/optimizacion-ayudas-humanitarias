# Sistema de Optimización para la Distribución de Ayudas Humanitarias

Proyecto final del curso **Análisis y Diseño de Algoritmos II**
Universidad del Valle · Sede Tuluá · Facultad de Ingeniería · Escuela de Ingeniería de Sistemas y Computación

| | |
|---|---|
| **Profesor** | Ing. Mateo Echeverry Correa |
| **Periodo** | 2026-II |
| **Fecha de entrega** | 9 de diciembre de 2026 |
| **Informe** | [`informe/Informe_Proyecto_Final_ADA_II.pdf`](informe/Informe_Proyecto_Final_ADA_II.pdf) |

### Integrantes

| Nombre | Código |
|---|---|
| Nicolás González | 202459700 |
| Camilo López | 202459691 |
| David Peña | 202459611 |

---

## De qué trata

En una emergencia hay centros de acopio con inventarios limitados, zonas afectadas con necesidades y prioridades distintas, y rutas con costo y capacidad que pueden estar bloqueadas. Casi nunca alcanza para todos, así que hay que decidir **cuántas unidades de cada ayuda enviar desde cada centro a cada zona**.

El programa recibe el escenario (desde la interfaz o desde un archivo JSON), revisa que los datos tengan sentido, arma solo un modelo de **programación lineal entera mixta** y lo resuelve con el solver **CBC** en dos fases:

1. **Cobertura:** maximiza la cobertura ponderada por prioridad (las zonas críticas pesan más).
2. **Costo:** con lo que recibe cada zona ya fijo, busca el plan de transporte más barato. Esta fase solo se acepta si nadie recibe menos y el costo no sube.

Antes de mostrar el plan, el programa vuelve a comprobar cada restricción por fuera de CBC. Si algo no cuadra, no lo publica.

El modelo cumple las 10 restricciones del enunciado (inventario, despacho, capacidad de ruta, rutas bloqueadas, demanda, demanda parcial, prioridad, no negatividad, indivisibilidad y varias ayudas) y agrega tres más:

- **A1 · Cobertura mínima:** una zona puede exigir un porcentaje mínimo de su demanda.
- **A2 · Reserva:** cada centro puede guardar una parte de su inventario para contingencias.
- **A3 · Presupuesto:** tope al gasto total de transporte.

Si el problema no tiene solución, el programa explica por qué: con las restricciones del enunciado, no enviar nada siempre es posible, así que la causa está en A1 o A3.

## Resultados principales

| Instancia | Centros × zonas × tipos | Variables | Cobertura ponderada | Costo sin fase 2 | Costo final | Tiempo |
|---|---|---|---|---|---|---|
| reducida_bb | 2 × 2 × 1 | 3 | 81.11 % | 17 | 17 | 0.08 s |
| pequena | 3 × 4 × 3 | 15 | 59.33 % | 9 599.69 | 9 599.69 | 0.10 s |
| conceptual | 3 × 5 × 4 | 52 | 94.25 % | 22 040 | 12 160 | 0.13 s |
| mediana | 5 × 12 × 5 | 169 | 86.90 % | 124 731.95 | 96 598.63 | 0.49 s |
| grande | 10 × 25 × 8 | 891 | 83.72 % | 286 521.24 | 169 092.25 | 0.66 s |

- Todas las instancias del enunciado se resuelven de forma óptima en menos de un segundo.
- En el escenario conceptual, la fase 2 baja el costo de transporte un 45 % sin quitarle nada a ninguna zona.
- El árbol de Branch and Bound hecho a mano para la instancia reducida (7 nodos) llega al mismo óptimo que el programa: x = (4, 2, 3), C = 73/90.

El análisis completo (modelo, decisiones, escalabilidad hasta 37 670 variables y Branch and Bound) está en el [informe](informe/Informe_Proyecto_Final_ADA_II.pdf).

## Requisitos

- Python 3.10 o superior (lo probamos con 3.12) con Tkinter, que viene con el instalador oficial de Windows.
- PuLP, que ya trae el solver CBC:

```powershell
pip install -r requirements.txt
```

## Cómo ejecutarlo

Interfaz gráfica:

```powershell
python src/main.py
```

Luego **Cargar JSON** → `instancias/conceptual.json` → **▶ Optimizar**. La interfaz tiene pestañas para editar centros, tipos de ayuda, zonas y rutas, y para ver los resultados: envíos, cobertura por zona y por tipo, demanda atendida y no atendida, rutas usadas, inventario restante y el modelo exacto que recibe CBC («Ver modelo»).

Desde la consola:

```powershell
python src/main.py instancias/grande.json
```

Resuelve e imprime el resumen. Otras opciones:

| Opción | Qué hace |
|---|---|
| `--gui` | abre la interfaz con ese archivo cargado |
| `--relajado` | resuelve la relajación lineal (sin enteros) |
| `--salida resultado.json` | guarda el resultado completo en JSON |
| `--limite 60` | límite del solver en segundos por fase |

## Pruebas y experimentos

```powershell
python -m unittest discover -s tests
```

Son 47 pruebas: modelo, dos fases, verificación de la solución, validación de datos, magnitudes extremas y lectura de archivos.

| Script | Qué hace |
|---|---|
| `python scripts/generar_instancias.py` | regenera las instancias pequeña, mediana y grande (semilla fija) |
| `python scripts/experimentos.py` | tablas de instancias, escalabilidad y sensibilidad a las prioridades (`informe/resultados/experimentos.json`) |
| `python scripts/branch_and_bound.py` | árbol de Branch and Bound de la instancia reducida (`informe/resultados/branch_and_bound.json`) |

## Estructura del proyecto

```
├── src/
│   ├── main.py           punto de entrada (interfaz o consola)
│   ├── interfaz.py       interfaz gráfica en Tkinter
│   ├── modelos.py        estructuras de datos del escenario
│   ├── lector.py         lectura del JSON y errores de formato
│   ├── validador.py      revisión del contenido (errores y avisos)
│   ├── servicio.py       flujo validar → construir → resolver → interpretar
│   ├── constructor.py    construcción automática del modelo en PuLP
│   ├── solver.py         CBC en dos fases y verificación de la solución
│   └── interpretador.py  tablas e indicadores del resultado
├── instancias/           escenarios de prueba en JSON
├── scripts/              generación de instancias, experimentos y Branch and Bound
├── tests/                pruebas automáticas (unittest)
├── informe/              informe final en PDF y resultados de los experimentos
└── requirements.txt
```

## Formato del escenario (JSON)

Un buen punto de partida es `instancias/conceptual.json`. Claves de la raíz:

- `nombre` y `presupuesto_maximo` (`null` = sin límite).
- `prioridades`, con la forma `{nombre: peso}`, por ejemplo `{"Crítica": 4, "Alta": 3, "Media": 2, "Baja": 1}`.
- `tipos_ayuda`: `nombre`, `indivisible`, `peso_unitario`, `importancia`.
- `centros`: `nombre`, `capacidad_despacho`, `inventario {tipo: unidades}`, `reserva_minima`, `activo`.
- `zonas`: `nombre`, `prioridad`, `demanda {tipo: unidades}`, `poblacion`, `cobertura_minima`.
- `rutas`: `origen`, `destino`, `costo`, `capacidad`, `disponible`.

Un par centro–zona que no aparece en `rutas` no tiene ruta. Una cantidad que falta vale 0. Las cantidades deben ser ≤ 2^53.

## Instancias incluidas

| Archivo | Para qué sirve |
|---|---|
| `reducida_bb.json` | 2 centros, 2 zonas, 1 tipo: análisis de Branch and Bound a mano |
| `pequena.json`, `mediana.json`, `grande.json` | los tres tamaños que pide el enunciado |
| `conceptual.json` | escenario conceptual del enunciado (3 × 5 × 4, ruta bloqueada, déficit) |
| `infactible.json` | cobertura mínima imposible: muestra el diagnóstico |
| `datos_invalidos.json` | datos con errores: muestra los mensajes de validación |
| `prueba_sustentacion.json` | escenario en blanco para armar uno en la sustentación |

## Tecnologías

Python 3.12 · PuLP 3.3.0 · CBC · Tkinter · unittest
