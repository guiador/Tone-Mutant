# Revisión Android 0.2.0 — 01/12/2026

Actualización de la bifurcación Java/Android (`versionCode 3`, `versionName 0.2.0`) con corrección de errores detectados en auditoría, internacionalización completa Español/Inglés, tema claro/oscuro, mejoras de accesibilidad para TalkBack y nuevas herramientas de flujo de trabajo sin ampliar permisos.

## Correcciones incluidas

- **Edición DSP inmediata tras aplicar JSON (`Engine.applyJsonInternal`)**: ahora guarda los 14 bytes enviados en `d.raw` (o `null` si el efecto es vacío), eliminando el bloqueo que impedía editar o aleatorizar parámetros DSP justo después de importar un tono JSON.
- **Reconexión USB y ciclo de vida (`AndroidManifest.xml`, `AndroidMidi.java`, `MainActivity.java`)**:
  - `MainActivity` declara `android:launchMode="singleTop"` para que `onNewIntent()` reciba la reconexión USB sin apilar una segunda actividad.
  - `AndroidMidi` implementa `onDeviceAdded` además de `onDeviceRemoved`, notificando a `ToneApp` para refrescar automáticamente la lista de puertos en *Conexión y diagnóstico*.
  - En Android 13+ (API 33+) usa `getDevicesForTransport(MidiManager.TRANSPORT_MIDI_BYTE_STREAM)` en lugar de `getDevices()`.
  - Selección preferente automática: prioriza el último puerto usado guardado en `SharedPreferences` y, en su defecto, cualquier puerto cuyo nombre contenga `CASIO`.
- **Sincronización automática (`Engine.java`)**:
  - Filtra `Program Change` a los canales `0..3`, evitando que cambios de programa de acompañamiento en canales `4..15` disparen resincronizaciones completas.
  - Suprime la doble resincronización tras `select()` durante la ventana de respuesta; al seleccionar tono en capas del mezclador `1..3`, consulta únicamente la capa modificada.
  - Protege la actualización de estado en `bypass()` dentro de `synchronized(this)`.
- **Selector de archivos Android (`MainActivity.java`)**: usa MIME `*/*` en `ACTION_OPEN_DOCUMENT` para JSON, instantáneas y copias ZIP, evitando que proveedores de documentos de Android deshabiliten archivos `.json`; la validación estricta de contenido se mantiene en `ToneState.fromJson()` y `MemoryBackup.read()`.
- **Accesibilidad TalkBack y validación numérica (`MainActivity.java`, `ToneApp.java`)**:
  - Los botones **Reducir / Decrease** y **Aumentar / Increase** actualizan `SeekBar.setStateDescription()` en Android 11+ (API 30+).
  - Los avisos intermedios de progreso durante `sync()` o `names()` se espacian a un máximo de 1 por segundo para no saturar la región viva (`ACCESSIBILITY_LIVE_REGION_POLITE`).
  - Los campos numéricos de *Memoria* y *Experimental* utilizan `num()` para mostrar mensajes claros en el idioma activo en lugar de `For input string`.

## Nuevas capacidades y mejoras

- **Internacionalización Español / Inglés (`I18n.java`, `Catalog.java`, `tools/export_android_assets.py`)**:
  - Catálogo bilingüe generado desde las definiciones Python (`display_name_es`/`display_name_en`, `description_es`/`description_en`, módulos DSP y calibración).
  - Selector de idioma persistente en *Conexión y diagnóstico* (`Automático (sistema)`, `Español`, `English`) con aplicación inmediata en toda la interfaz.
- **Tema claro/oscuro y edge-to-edge (`styles.xml`, `values-night/styles.xml`, `MainActivity.java`)**:
  - Tema día/noche nativo con resolución dinámica de `textColorPrimary` y soporte `WindowInsets.Type.systemBars() | WindowInsets.Type.ime()` en API 30+.
- **Deshacer / Alternar A-B (`Engine.undo()`, `ToneState.copy()`)**:
  - Guarda una instantánea completa antes de aleatorizar o aplicar un JSON y permite alternar entre el estado anterior y el actual con confirmación explícita.
- **Envío inmediato opcional (`ToneApp.liveSend`)**:
  - Desactivado por defecto para conservar la seguridad con TalkBack; cuando el usuario lo activa explícitamente, envía cambios al soltar el `SeekBar` o con *debounce* de 200 ms al pulsar Reducir/Aumentar.
- **Biblioteca local privada (`ToneLibrary.java`)**:
  - Permite guardar, cargar a vista previa y borrar tonos JSON dentro del almacenamiento privado de la app (`files/library`), con validación estricta de nombres y sin permisos de almacenamiento.
- **Mezclador y firma release (`MainActivity.java`, `app/build.gradle`)**:
  - El mezclador resuelve el nombre del instrumento en el catálogo y evita mostrar `Tono 0` cuando aún no hay lectura.
  - `app/build.gradle` soporta firma `release` opcional mediante variables de entorno o propiedades (`TONE_MUTANT_KEYSTORE*`).

## Evidencia y límites de verificación

Ejecución tras los últimos cambios:

- **Suite Android (`:app:testDebugUnitTest`)**: **96 pruebas aprobadas, 0 fallos, 0 errores, 0 omitidas**:
  - `ProtocolTest`: 14
  - `EngineTest`: 34
  - `MemoryBackupTest`: 8
  - `ToneLibraryTest`: 2
  - `NativeUiTest` (Robolectric API 28 y 35): 32
  - `DocumentFilesTest` (Robolectric API 24, 25 y 35): 6
- **Lint (`:app:lintDebug`)**: 0 errores, 1 aviso (`OldTargetApi` por `targetSdk 35`).
- **Compilación (`:app:assembleDebug`, `:app:assembleDebugAndroidTest`)**: `BUILD SUCCESSFUL`; `app-debug.apk` universal Java de 201.675 bytes con **0 bibliotecas `.so`**.
- **Suite de escritorio Python (`QT_QPA_PLATFORM=offscreen`)**: 57 pruebas aprobadas (`OK`).
- **Pendiente de verificación física**: las pruebas Android siguen usando transportes simulados y Robolectric; quedan pendientes la prueba física por USB-OTG con un teclado Casio real y la escucha humana con TalkBack.
