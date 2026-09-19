# Chronex

Chronex es una librería Python local para inferir formatos temporales y auditar
la calidad de series de tiempo. Está pensada para exportaciones industriales y
SCADA, pero no contiene dependencias ni conceptos específicos de ese dominio.

Su regla central es deliberadamente conservadora: no busca un patrón que
simplemente pueda parsear un valor; busca la interpretación que mejor explica
la serie completa. Cuando dos interpretaciones siguen siendo equivalentes,
devuelve `AMBIGUOUS` en lugar de asumir `dayfirst`.

## Instalación

Requiere Python 3.11 o posterior. El núcleo usa exclusivamente la biblioteca
estándar.

```bash
python -m pip install -e .
```

Para desarrollar y ejecutar la suite:

```bash
python -m pip install -e ".[test]"
pytest
```

## Quick start

```python
import chronex

profile = chronex.analyze("scada.csv")

print(profile.timestamp_column)
print(profile.format_pattern)
print(profile.detected_cadence)
print(profile.duplicate_count)
print(profile.missing_slot_count)
print(profile.status)
```

El archivo es el único argumento obligatorio. Chronex detecta encoding,
delimitador entre `,`, `;`, tab y `|`, presencia de header, columnas temporales
y el eje temporal principal.

Puede fijarse la columna sin permitir fallback silencioso:

```python
profile = chronex.analyze("scada.csv", timestamp_column="DateTime")
```

Este uso activa un fast path: el lector conserva en memoria únicamente la
columna solicitada y el motor no evalúa las demás. Si también se necesita el
inventario completo de columnas temporales, debe solicitarse explícitamente:

```python
profile = chronex.analyze(
    "scada.csv",
    timestamp_column="DateTime",
    discover_other_temporal_columns=True,
)
```

Si la columna indicada no existe, se lanza `TimestampColumnNotFoundError`.

Cuando el header es conocido, `timestamp_column=` es la opción más eficiente:
omite por completo el muestreo y el ranking de auto-discovery. Sin esa opción,
Chronex continúa descubriendo el eje temporal de forma automática mediante una
muestra determinística acotada y confirma después los candidatos finalistas
contra todas las filas.

## Qué analiza

- semántica normalizada del header y evidencia real del contenido;
- formatos con órdenes YMD, YDM, DMY y MDY, separadores `-` y `/`;
- hora de 24 horas, hora de 12 horas con AM/PM, espacio o `T`;
- offsets explícitos `Z` y `±HH:MM`, sin inventar una zona ausente;
- consistencia `all_naive`, `all_aware` o `mixed_awareness`;
- dirección ascendente, descendente o desordenada, y reversals;
- cadencia dominante robusta, duplicados de timestamp, gaps y missing slots;
- cobertura temporal, valores inválidos y segmentos con formatos mezclados.

El orden original nunca se modifica durante la inferencia. El catálogo se
genera combinando componentes y se poda por estructura antes de parsear la
serie completa con cada candidato compatible.

## Estados

| Estado | Significado |
|---|---|
| `DETECTED` | Un candidato supera la evidencia mínima y tiene separación suficiente. |
| `AMBIGUOUS` | Dos órdenes de fecha plausibles no pueden distinguirse. |
| `NO_MATCH` | No hay patrón soportado o la evidencia global es insuficiente. |
| `MIXED_FORMAT` | Dos o más segmentos requieren patrones distintos. |

Por ejemplo, `01/02/2026` aislado es ambiguo. En cambio,
`01/02/2026, 02/02/2026, 03/02/2026` favorece DMY porque produce una serie
diaria continua, mientras que MDY produce saltos mensuales irregulares.

La política de inferencia está centralizada en `InferencePolicy`. El default
SCADA exige al menos dos tercios de parseo y cobertura de filas, score mínimo
de 0.65 y separación de 0.08. El umbral permite seguir diagnosticando datasets
pequeños con un registro inválido; no convierte la detección en validación. Un
consumidor puede endurecerlo sin cambiar el motor:

```python
from chronex import TemporalFormatInferer

inferer = TemporalFormatInferer(minimum_parse_ratio=0.98)
```

## Resultado y auditabilidad

`TemporalProfile` expone el resultado programático completo:

```python
profile.temporal_columns
profile.confidence
profile.direction
profile.timezone_awareness
profile.first_timestamp
profile.last_timestamp
profile.invalid_rows
profile.duplicates
profile.missing_ranges
profile.reversals
profile.format_segments
profile.source_format_variants
profile.implicit_midnight_count
profile.implicit_midnight_rows
profile.candidates
```

Cada candidato conserva `parse_ratio`, monotonicidad, ratios de cadencia,
cobertura, missing slots estimados, duplicados, reversals, evidencia
determinística y score. Los gaps gigantes se penalizan por la cantidad de slots
que implican, no solo por ser múltiplos de la cadencia.

La confianza combina calidad absoluta y separación respecto del segundo
candidato. La calidad incluye parse ratio, cobertura de filas, monotonicidad,
continuidad/cadencia, cobertura temporal y evidencia matemática. Una decisión
ambigua se limita siempre a una confianza inferior a 0.5.

Una fila inválida que encaja exactamente en otro patrón conocido se considera
evidencia de `MIXED_FORMAT`, incluso si es la única transición. Texto arbitrario
como `garbage` no crea por sí solo un formato alternativo y se conserva en
`invalid_rows`/`invalid_values`.

Los timestamps aware se normalizan internamente a UTC solo para comparaciones
y deltas absolutos. Por eso offsets distintos pueden producir correctamente
una cadencia común. Una mezcla aware/naive nunca asigna UTC a los valores naive:
se reporta como `mixed_awareness`, con formato inconsistente y sin calcular una
dirección, cadencia o cobertura engañosa.

## Implicit midnight

Cuando una representación válida contiene la fecha completa pero omite toda la
hora, su significado temporal es medianoche. Por ejemplo, para cadence,
duplicados, dirección y gaps, Chronex interpreta:

```text
2026-01-01
```

como el valor temporal:

```text
2026-01-01 00:00:00
```

Esto no altera la representación original. Una serie como:

```text
2026-01-01
2026-01-01 00:10:00
2026-01-01 00:20:00
```

puede devolver `MIXED_FORMAT`, porque realmente usa `%Y-%m-%d` y
`%Y-%m-%d %H:%M:%S`, y al mismo tiempo obtener una cadencia de diez minutos,
cero missing slots y dirección ascendente. `source_format_variants` conserva
ambos formatos exactos; `implicit_midnight_count` e
`implicit_midnight_rows` permiten auditar las filas date-only que participaron
en una serie con hora. Un dataset completamente date-only mantiene su formato
diario y no se etiqueta como implicit midnight.

La regla no inventa timezone ni se extiende a segundos o minutos omitidos. Por
ejemplo, mezclar `%H:%M` con `%H:%M:%S` continúa siendo una diferencia real de
formato de origen.

## Cobertura temporal desconocida

`temporal_coverage` es un `float` únicamente cuando Chronex puede calcularla de
forma temporalmente segura. El valor `None` significa «no calculable», por
ejemplo cuando no existe una cadencia segura o cuando se mezclan timestamps
aware y naive. No significa ni 0 % ni 100 % de cobertura. `to_dict()` conserva
`None`, `to_json()` lo serializa como `null` y `summary()` lo muestra como
`unknown`.

Para logs, APIs o reportes:

```python
payload = profile.to_dict()
json_text = profile.to_json(indent=2)
print(profile.summary())
```

## Motor sobre datos cargados

```python
from chronex import TemporalFormatInferer

result = TemporalFormatInferer().detect(timestamps)
```

También puede validarse una cadencia conocida con
`expected_cadence=timedelta(minutes=5)` tanto en `detect` como en `analyze`.
Una `expected_cadence` debe ser estrictamente mayor que cero; cero y valores
negativos lanzan `ValueError` incluso si la entrada contiene un único timestamp
o no produce deltas.

## Verificación de formato

```python
if not chronex.uses_format("scada.csv", "%Y-%m-%d %H:%M:%S"):
    raise SystemExit("El archivo no usa el formato requerido")
```

`uses_format` es una abstracción del mismo motor y solo devuelve `True` para
un resultado `DETECTED` exacto, homogéneo y sin filas inválidas. Esta es una
operación de validación, distinta de detectar el formato dominante.

La tolerancia debe ser explícita:

```python
is_compatible = chronex.uses_format(
    "scada.csv",
    "%Y-%m-%d %H:%M:%S",
    maximum_invalid_ratio=0.01,
)
```

Incluso con tolerancia, un estado ambiguo, mixto o sin evidencia suficiente
siempre devuelve `False`.

En particular, implicit midnight no relaja esta validación. Si un archivo mezcla
una fila `%Y-%m-%d` con filas `%Y-%m-%d %H:%M:%S`, `analyze()` puede calcular su
semántica temporal, pero `uses_format()` devuelve `False` para ambos formatos
porque ninguno describe de forma exacta y exclusiva toda la representación de
origen.

## Descubrimiento automático y rendimiento

Sin `timestamp_column=`, Chronex realiza dos etapas determinísticas:

1. inspecciona los headers y las primeras 64 filas físicas para medir evidencia
   estructural, validez de calendario y semántica del nombre, sin ejecutar la
   inferencia temporal completa;
2. carga y analiza sobre todas las filas como máximo los tres candidatos mejor
   clasificados.

La muestra solo decide qué columnas merecen el análisis completo. Nunca se usa
para la inferencia final de formato, formatos mixtos, inválidos, cadence,
duplicados, reversals, gaps, missing slots ni cobertura. Por ello, evidencia que
aparece después de la fila 64 sigue formando parte del resultado final. Un
header sugerente no basta si su contenido no es temporal, y columnas sin un
nombre especial todavía pueden ganar por evidencia real del contenido.

Cuando el consumidor ya conoce el header, pasar `timestamp_column=` sigue
siendo el fast path recomendado: hace una sola carga selectiva y evita la etapa
de auto-discovery. `discover_other_temporal_columns=True` solicita de forma
explícita el análisis adicional cuando ese inventario también es necesario.

## Arquitectura

El paquete separa I/O (`FileInspector`), selección de columna
(`TimestampColumnDetector`), catálogo (`PatternGenerator`), parseo exacto,
análisis temporal, cadencia, duplicados, gaps, scoring, formatos mezclados e
inferencia. Las dependencias se inyectan en los componentes principales para
facilitar tests y extensiones sin convertir la API pública en un contenedor de
servicios.

## Limitaciones de 0.1.0 y roadmap

La versión inicial se centra en CSV y formatos numéricos explícitos. Aún no
interpreta nombres de meses, timestamps Unix, seriales Excel, fechas sin año,
locales, DST, Excel, Parquet o bases de datos. La separación entre generación,
poda, parseo e I/O permite añadirlos como adaptadores o familias de candidatos
sin cambiar el motor de scoring.

La continuidad densa es evidencia útil para el perfil SCADA por defecto, pero
no es una prueba matemática universal. Por ejemplo, `2026-01-01,
2026-02-01, 2026-03-01` puede ser una serie mensual YMD o una serie diaria YDM.
Chronex conserva por ahora el sesgo de continuidad existente; una futura
política seleccionable podrá adoptar una postura todavía más conservadora.

La cadencia expone sus ratios exacto y múltiplo en los candidatos, pero no una
`cadence_confidence` independiente: con pocos deltas, un GCD matemáticamente
válido puede seguir teniendo evidencia estadística débil. Se evita publicar
una métrica no justificada hasta definir una política formal.

El fast path explícito reduce significativamente la memoria retenida. El
descubrimiento automático también evita cargar y parsear exhaustivamente todas
las columnas: usa una muestra acotada para el ranking y reserva el análisis de
la serie completa para una shortlist de hasta tres columnas.

El soporte futuro previsto incluye ISO 8601 ampliado, fracciones de segundo,
Unix en varias precisiones, Excel, PostgreSQL, Parquet y políticas configurables
para anomalías y formatos mixtos.
