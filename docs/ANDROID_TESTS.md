# Verificación de Tone Mutant Android 0.1.0

Este documento conserva la evidencia de la versión inicial. Para la revisión
0.1.1, consulte [ANDROID_REVISION_0.1.1.md](ANDROID_REVISION_0.1.1.md) y los informes
JUnit/Lint de su propia entrega; las pruebas físicas de 0.1.0 no se atribuyen a
una APK posterior.

Fecha de trabajo: 22 de octubre de 2026. Entorno Windows, sin Android Studio ni
WSL. Java 17, Gradle Wrapper 8.14.3, Android Gradle Plugin 8.9.2, SDK 35. Android
mínimo API 24 / 7.0. Variante distribuida: debug, paquete `org.tonemutant.android`.

## Comprobaciones reproducibles

Desde la raíz:

```powershell
.\android\tools\build-windows.ps1 -Tasks ':app:testDebugUnitTest',':app:lintDebug',':app:assembleDebug',':app:assembleDebugAndroidTest'
$env:QT_QPA_PLATFORM='offscreen'
.\.runtime\python312\Scripts\python.exe -m unittest discover -s tests -v
```

Resultados de la revisión final se conservan en los XML de JUnit y el informe
Lint incluidos en la entrega. La batería Java contiene 55 ejecuciones: 14 de
protocolo, 25 de controlador/modelo y 16 de interfaz (ocho casos en API 28 y en
API 35). Las 52 pruebas de escritorio pasaron sin cambios al producto Python.

### Motor Java y equivalencia

- Comparación con oráculos generados por Python para 243 definiciones y 24.276
  valores codificados/decodificados. Los vectores no se obtienen de Java.
- Todos los 16.384 enteros de 14 bits; todos los 16.384 valores de la prueba de
  decodificación de ataque/liberación; delay de 1 a 1099.
- Empaquetado 8→7 bits para distintas longitudes, incluida la entrada vacía;
  paquetes completos con índices y longitudes mayores que 127.
- Construcción TON completa a partir de 243 respuestas sintéticas y comparación
  de los 456 bytes con Python, seguida de comparación del envoltorio de 492 bytes.
- CRC de transferencia bulk y TON, rechazo de corrupción, longitudes inválidas,
  nombres que exceden la capacidad y entradas no ASCII del nombre TON.
- Fragmentos SysEx, bytes de tiempo real intercalados, running status, límite de
  memoria del parser y miles de secuencias MIDI aleatorias.
- Importación/exportación JSON para los tres modelos y los 31 efectos; valores
  de listas de base uno; rechazo de duplicados, fracciones y tipos incorrectos.
- JSON parcial: sólo transmite los campos presentes y conserva los demás.
- Límites CT-X700/800, bloqueo de memoria de usuario y edición experimental en
  el propio controlador, además de la interfaz.
- Correlación de consultas por categoría, memoria, conjunto, bloque y parámetro;
  cancelación, transporte desconectado, sincronización de todos los controles
  exclusivamente mediante lecturas y consulta de los 100 nombres de memoria.
- Transferencia de 456 bytes en bloques de hasta 128 bytes con ACK; coincidencia
  de destino de los ACK; descarga con validación CRC y fin de sesión.
- Reproducción de 123 respuestas de la captura de exploración real del 19/10,
  sin enviar mensajes; orígenes históricos explícitos e instantáneas compatibles.

Estas comprobaciones prueban el software con un transporte sustituido. No
certifican los tiempos reales, los ACK de un modelo físico ni efectos audibles.

### Framework Android simulado

`NativeUiTest` utiliza Robolectric 4.14.1 con las APIs de Android 9 (28) y Android
15 (35). Comprueba:

- Arranque y renderizado de las 13 secciones sin un dispositivo MIDI.
- Las 13 barras de los parámetros principales exponen rangos y foco nativos.
- Etiquetas asociadas a los campos y botones con texto y mínimo de 48 dp.
- Edición experimental inicialmente deshabilitada y activación mediante casilla.
- Región de avisos accesible del framework.
- Mover una barra no transmite MIDI automáticamente.
- Memoria visible para modelos compatibles y bloqueada en CT-X700/800.
- Recreación de la actividad conserva la sección y la instancia del motor.

Las pruebas detectaron y permitieron corregir una diferencia entre el mínimo de
altura de TextView y el de View en los botones. El tiempo de espera de la prueba
de cambio de modelo respeta la actualización agrupada de la aplicación.

No se sustituyen las voces, gestos o comportamiento físico de TalkBack por una
afirmación de validación humana. Los cinco tests `NativeAccessibilityTest` están
compilados en la APK instrumentada y se ejecutaron posteriormente en el teléfono,
según la sección de prueba física que aparece más abajo.

### Compilación, Lint y arquitecturas

- APK de aplicación y APK de instrumentación compiladas desde Windows.
- Lint sin errores. Los avisos restantes se conservan en el informe, incluidos
  el target SDK 35 frente a versiones posteriores y los relativos a respaldo.
- La APK se inspecciona como ZIP: contiene DEX y no contiene `lib/` ni `.so`.
  No filtra ABI: el mismo paquete sirve para procesos Android de 32 y 64 bits.
- La firma de desarrollo se verifica con `apksigner`; no se publica ni se
  incorpora la clave privada a las fuentes.
- La entrega incluye el código fuente correspondiente y SHA-256 de sus archivos.

El equipo presenta una anomalía de Java en el canal Unix usado por el selector.
El script diagnostica el caso, prueba TCP y usa una corrección temporal sólo en
el proceso de construcción. No modifica el JDK instalado ni el código Android.
El SDK también emite un aviso de diferencias entre versiones de XML de paquetes;
no impidió la construcción. Los mensajes completos quedan en los informes de
construcción locales; no se confunden con fallos del motor de la aplicación.

## Prueba realizada en teléfono — 22/10/2026

Después de la compilación inicial se conectó un Samsung SM-A065M con Android 16
(API 36). La APK universal de la entrega se instaló por ADB, junto con su APK de
instrumentación, sin errores de instalación. El teléfono declara USB host, MIDI y
las ABI arm64-v8a, armeabi-v7a y armeabi. Esta ejecución no demuestra por separado
el funcionamiento en un proceso de 32 bits.

Comando ejecutado con la pantalla encendida:

```text
adb shell am instrument -w org.tonemutant.android.test/android.test.InstrumentationTestRunner
OK (5 tests)
Time: 7.189
```

Pasaron las cinco pruebas instrumentadas: arranque con controles nativos y sin
conexión MIDI automática, navegación por las 13 secciones, relaciones de etiquetas
de los campos, rangos y foco nativos de las 13 barras principales y controles
experimentales inicialmente deshabilitados.

El primer intento, con el teléfono en estado Dozing, produjo dos fallos al
inspeccionar las secciones después de seleccionarlas. Tras encender la pantalla
con KEYCODE_WAKEUP, la misma APK y las mismas pruebas pasaron completas; no se
modificó la aplicación para obtener ese resultado. Para repetir las pruebas debe
mantenerse la pantalla encendida y sin una pantalla de bloqueo que las oculte.

TalkBack estaba habilitado en la configuración del teléfono. No se escuchó ni
validó su salida hablada: las pruebas verifican propiedades de controles nativos.
Android no mostraba dispositivos MIDI conectados. El usuario indicó que todavía
no tiene el adaptador OTG a USB tipo A y dejó la conexión con el Casio para después.

## Pendientes de validación física

Durante la compilación inicial no había teléfono conectado; la prueba posterior
del SM-A065M se documenta arriba. Continúan pendientes una ejecución explícita
en 32 bits, la escucha con TalkBack y la comunicación con el Casio desde Android.
La evidencia de lectura del CT-X800 de escritorio se
conserva con su fecha y no se presenta como evidencia de una conexión Android.

Flujo de validación recomendado al disponer del teléfono:

1. Instalar la APK y recorrer las secciones con TalkBack y teclado físico.
   Confirmar nombres, valores, rangos, orden de foco, casillas y avisos; probar
   texto ampliado y orientación horizontal/vertical.
2. Conectar el Casio por OTG, revisar el diagnóstico, seleccionar ambos puertos
   y sincronizar sin escrituras. Guardar el registro MIDI.
3. Desconectar durante una consulta: comprobar aviso, cancelación, invalidación
   de lecturas y reconexión explícita.
4. Cambiar un parámetro documentado de forma controlada, consultar su respuesta,
   escuchar el resultado en el instrumento y restaurar el valor original.
5. Probar JSON, primero al tono actual y después al tono base identificado.
   Confirmar que un JSON parcial no cambia otros controles.
6. En modelos con memoria, hacer una copia ZIP antes de probar una posición
   prescindible, renombrar, importar, exportar, copiar y mover. No ejecutar esta
   etapa en CT-X700/800.
7. Probar expresamente en un teléfono de 32 bits y otro de 64 bits para añadir
   evidencia física a la compatibilidad estructural de la APK universal.

Las funciones experimentales y la exportación TON de CT-X700/800 permanecen
identificadas como tales; una consulta sin respuesta impide generar un archivo
completo en vez de sustituir sus datos por una captura antigua.
