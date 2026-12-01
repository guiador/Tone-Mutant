# Revisión Android 0.1.1 — 22/10/2026

Revisión del código modificado por la auditoría externa entregada por el usuario.
La versión anterior queda conservada; esta entrega tiene versionCode 2 y usa la
misma identidad de aplicación y firma de desarrollo local.

## Hallazgos y resolución

- **Cambio de instrumento:** la corrección a 228 es necesaria. El valor decimal
  228 se codifica como `64 01` con pares MIDI de siete bits. El portado inicial
  usaba erróneamente 356 (`64 02`). Se mantienen corregidos tanto selección como
  restauración de tono base de JSON. Las pruebas verifican también los dos bytes
  de dirección, sin deducir el resultado del mismo constructor que se prueba.
- **Guardado:** se restaura `openOutputStream(uri, "wt")` y se concentra en
  `DocumentFiles`. La sobrecarga con modo existe desde API 3; la auditoría la
  situaba incorrectamente en API 26. La variante sin modo equivale a `w` y puede
  no truncar, según el proveedor. Véase la [referencia oficial de Android](https://developer.android.com/reference/android/content/ContentResolver#openOutputStream(android.net.Uri,%20java.lang.String)).
  Se prueba la sustitución de un documento largo por otro corto y los fallos de
  proveedor, incluyendo Android 7.0 y 7.1 simulados.
- **DSP incompleto:** se conserva la protección contra valores nulos y se ajusta
  su comportamiento. Cuando existen bytes del dispositivo, un valor ausente no
  los sustituye por un extremo del rango. Sin bytes originales se utilizan los
  mismos valores iniciales que al seleccionar normalmente el efecto. Se valida
  longitud y formato de siete bits del bloque.
- **Entrada numérica:** se mantienen mensajes en español para campos vacíos o
  inválidos. Reducir/Aumentar limita el número antes de operar para impedir el
  desbordamiento con `2147483647` o `-2147483648`. Preparar un valor no envía MIDI.
- **Puertos:** se conservan la selección inicial del primer puerto disponible,
  comprobación de índices y verificación de referencias nulas antes de abrir.
- **ZIP:** se admite organización en carpetas y metadatos `._` sin extraer rutas
  al disco. Se rechazan posiciones repetidas, archivos inesperados y TON dañados.
  Se limitan también entradas y datos descomprimidos de elementos ignorados:
  omitir un archivo no debe permitir una expansión ilimitada.
- **Respaldo Android:** se mantienen las exclusiones explícitas de respaldo.
- **Entrega:** el empaquetador obtiene versión y nombre de la APK de los metadatos
  generados por Gradle y permite exigir una versión. Así no etiqueta una revisión
  nueva como 0.1.0 ni modifica su entrega histórica.

## Evidencia y límites

Resultado final: **78 pruebas aprobadas, cero fallos y cero errores**.

| Batería | Ejecuciones |
| --- | ---: |
| Protocolo y oráculos Python | 14 |
| Motor, JSON y DSP | 30 |
| Copias ZIP | 8 |
| Interfaz Android simulada, API 28 y 35 | 20 |
| Proveedor de documentos, API 24, 25 y 35 | 6 |

`testDebugUnitTest`, `lintDebug`, `assembleDebug` y `assembleDebugAndroidTest`
finalizaron con `BUILD SUCCESSFUL` (3 min 47 s). Lint: cero errores y un aviso
`OldTargetApi` por target SDK 35. Se conserva el informe completo. La APK es
universal Java y no contiene bibliotecas `.so`; se verifica su firma de desarrollo
y se calcula el manifiesto SHA-256 de todos los archivos entregados.

Los resultados de esta revisión se incluyen en `resultados/` y `MANIFIESTO.json`
de la entrega 0.1.1. Los tests de Android son simulaciones del framework y los
tests MIDI usan transportes sustituidos. El recuento exacto y fallos se toman de
los XML JUnit de la construcción de esta versión.

No había teléfono conectado en ADB al comenzar esta revisión. Las cinco pruebas
físicas realizadas anteriormente pertenecen a la APK 0.1.0; no certifican esta
APK nueva. No se realizaron pruebas nuevas con TalkBack ni con el Casio. El
usuario dejó las pruebas MIDI físicas pendientes hasta disponer del adaptador OTG.
