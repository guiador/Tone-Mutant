# Tone Mutant Android 0.3.2

Portado del motor Python a Java con interfaz Android nativa en español e inglés. La versión
de escritorio permanece en la raíz del repositorio; Android está en esta carpeta.

La revisión **0.3.2** (`versionCode 6`) incorpora los 3 bloques de precisión para conversión Yamaha → Casio:
- **Voces PSR/XG + presupuesto automático de 2 DSP:** tabla verificada `yamaha_psr_ctx_voices.json` (`79` voces reales PSR-463 + `128` fallbacks AiX sin DSP) y unificación/degradación automática para evitar *DSP drop-out* y respetar el límite de 2 DSP del CT-X.
- **Mapas por tipo de kit + `auto-kit`:** soporte ampliado para kits Yamaha MSB 127 y 126 (incluyendo `127:0:80 → Standrd2` y `126:0:40 → LatinSt1`), mapas dedicados (`yamaha-brush-ctx`, `yamaha-elec-dance-ctx`, `yamaha-orch-ctx`, `yamaha-latin-perc-ctx`) y promoción automática de pistas `perc` latinas a `LatinSt1 (49)`.
- **Perfiles reales de efectos Casio (`0x40..0x48`):** `ctx_effect_profiles.json` con bloques maestros Reverb/Chorus/Delay de 73 bytes extraídos de 248 `.AC7` de fábrica y envíos `MIXR` calibrados (`auto`, `none`, `ballad`, `latin`, `rock`, `dance`, `jazz`, `pop`).

La revisión **0.3.1** (`versionCode 5`) corrige los 2 bugs binarios de *roundtrip* AC7 detectados con los 248 ritmos reales de CT-X (bloques `ELMT` con longitud extendida y streams `DRUM`/`OTHR` compartidos o huérfanos) y añade:
- Diagnóstico AC7 de **DSP drop-out**, límite de 2 DSP, filtros EQ (`0x36`), sustituciones de batería (`0x31..0x33`) y tonos **Forced Stereo** paneados.
- **Intercambio de bloques V3/V4 ↔ V1/V2**, **Fade-In / Fade-Out** de Intro/Final (con opción de repetir Variación 1/2), **ajustes de pista/octava** (*Breakpoint*, límites bajo/alto, cambio y espejo de octava) y **combinación (*Remix/Merge*) de variaciones** entre dos AC7.
- **5 plantillas de bancos de utilidad RBK** (`MIDI Control 1/2` y `Panning 1/2/3`) con advertencia automática de tonos **Forced Stereo**.

La revisión **0.3.0** (`versionCode 4`) añade el estudio completo **CT-X Studio** en Java puro (sin bibliotecas nativas):
- **Conversor Yamaha STY → AC7** (SFF1/SFF2, `CASM`, generación limpia de 8 partes desde cero sin plantilla obligatoria, mapa oficial `yamaha-xg-ctx` + `twokit-std-latin`, kits `Bank 120`, mezcla `MIXR` por elemento, silencios `0xFF`, batería *one-shot*, antirebote de 4 ticks y cuantizador opcional `1/16` / `1/32`).
- **Editor/Inspector AC7 y Ritmos USB en vivo** (lectura de las 10 ranuras `#196–#205`, respaldo automático antes de subir y verificación de lectura exacta byte a byte).
- **Editor de bancos RBK** (`U1`/`U2`/`L`, volúmenes, paneos y recálculo de CRC-32).
- **Correcciones TalkBack:** desplazamiento automático al inicio al cambiar de sección, eliminación de `contentDescription` redundante en `Spinner`s con `labelFor` (para que TalkBack anuncie siempre el valor seleccionado), y `minHeight ≥ 48 dp` + `hint` en el diálogo de nombre.

La revisión 0.2.0 (`versionCode 3`) conserva todas las garantías de 0.1.1 (parámetro 228,
guardado con modo `wt`, preservación de bytes DSP y validación numérica/ZIP) y añade
internacionalización (Automático/Español/Inglés), tema claro/oscuro compatible con
edge-to-edge en Android 15–16, detección preferente de puertos CASIO y reconexión USB
`singleTop`, corrección de edición DSP tras importar JSON, filtrado de canales en `autoSync`,
deshacer / alternar A-B, biblioteca local privada de tonos JSON y envío inmediato opcional
(desactivado por defecto para TalkBack). Los detalles de la revisión se documentan en
`../docs/ANDROID_REVISION_0.2.0.md`. La APK 0.1.0 y 0.1.1 conservan sus entregas históricas.

## Requisitos y arquitecturas

- Android 7.0 / API 24 o posterior, con servicio MIDI del fabricante.
- Una APK universal, sin bibliotecas nativas `.so`: no impone una ABI y admite
  teléfonos Android de 32 y 64 bits (incluidos ARMv7 y ARM64).
- Para conexión directa al Casio: USB host/OTG, cable de datos y alimentación del
  instrumento. No es un sintetizador de audio: el sonido se produce en el Casio.
- No requiere instalar Python en el teléfono. Para construir en Windows se usan
  JDK 17, Android SDK y Gradle Wrapper; Android Studio y WSL no son necesarios.

La compatibilidad de arquitectura es una propiedad del paquete Java, no una
prueba física en todas las arquitecturas. Las limitaciones de modelos y funciones
experimentales se conservan.

## Instalar y conectar

1. Copiar la APK al teléfono y abrirla. Si Android lo solicita, permitir instalar
   aplicaciones desde la aplicación que abrió el archivo. Es una APK de prueba,
   firmada con la clave de desarrollo local; no es una publicación en Google Play.
2. Encender el Casio. Conectar **USB TO HOST** al teléfono mediante un cable de
   datos y un adaptador OTG apropiado. El teléfono actúa como host.
3. Si el fabricante ofrece un interruptor OTG, activarlo en sus ajustes de
   conexiones. Aceptar los diálogos de acceso/apertura USB que Android presente.
   La aplicación se registra para dispositivos USB MIDI estándar.
4. Abrir **Conexión y diagnóstico**, elegir el modelo, pulsar **Usar modelo**,
   actualizar la lista y seleccionar entrada y salida. Los rótulos indican la
   dirección desde el punto de vista de la aplicación.
5. Pulsar **Conectar puertos MIDI** y **Sincronizar**. La conexión no ejecuta
   escrituras automáticamente. Los avisos distinguen ausencia de USB, ausencia
   de puertos, desconexión y tiempo de espera sin respuestas.

La opción del sistema «Usar USB para MIDI» generalmente presenta el teléfono
como periférico para otro host. No es normalmente la ruta requerida cuando el
teléfono controla un Casio USB. No se necesita depuración USB para usar la app.
El sistema controla el acceso MIDI; la aplicación no solicita acceso USB crudo ni
permisos generales de almacenamiento. El botón **Diagnosticar** muestra las
capacidades declaradas, dispositivos USB y puertos MIDI, y ofrece abrir Ajustes.

## Accesibilidad

Se usan `Button`, `SeekBar`, `EditText`, `Spinner`, `CheckBox`, `TextView` y
diálogos nativos. Hay etiquetas enlazadas a los campos, rangos nativos,
descripciones de barras, títulos, estados de lectura y región de avisos. Los
botones tienen altura mínima de 48 dp. Se conserva navegación con teclado físico.

Las barras y casillas preparan un valor; los botones **Enviar** lo transmiten.
Hay campos numéricos y botones Reducir/Aumentar como alternativas a las barras.
Los mensajes recibidos no se reenvían como escrituras. Cambiar un efecto o una
sección reconstruye su panel; una actualización normal conserva sus controles.

Las pruebas de jerarquía Android y propiedades accesibles se distinguen de una
escucha real con TalkBack. Véase `../docs/ANDROID_TESTS.md` para los resultados y
los pendientes, sin atribuir pruebas físicas a simulaciones.

## Funciones transportadas

| Escritorio | Android |
| --- | --- |
| Modelos CT-X700/800, 3000/5000, 8000IN/9000IN | Mismos modelos y catálogos: 600, 900 y 900 tonos |
| 14 parámetros principales | Controles nativos, codificación y rangos por modelo |
| 13 avanzados | 3 documentados y 10 experimentales deshabilitados inicialmente |
| Efectos DSP | 31 definiciones, incluidas 3 ocultas tras habilitar Experimental; cuatro ranuras y bypass |
| DSP Delay | Conserva el empaquetado decimal de los bytes 12–13 |
| Mezclador | Tono, volumen y panorámica de cuatro capas |
| Sincronización y cambio de instrumento | Lecturas correlacionadas y resincronización agrupada tras Program Change |
| Aleatorización | Principales, tono y 1–2 efectos, parámetros de cada DSP y nombres |
| JSON | Importar, revisar y aplicar; exportar y visualizar; combos de base uno en disco |
| JSON parcial | Sólo escribe los campos presentes; conserva los parámetros omitidos |
| TON | Lectura completa del tono actual, construcción HBR de 456 bytes, envoltorio y validación CRC |
| Memoria 801–900 | Nombres, seleccionar, guardar tono actual, importar/exportar TON, renombrar y borrar |
| Reorganizar memoria | Copiar, intercambiar y mover desplazando las posiciones intermedias |
| Operaciones múltiples | Copia ZIP, restauración y borrado de posiciones seleccionadas |
| Carpetas/arrastrar y soltar de PC | Selector de documentos Android y acciones explícitas con posiciones numéricas |
| Experimental | Capturas históricas identificadas, consultas finitas, instantáneas compatibles y comparación |
| Calibración | Catálogo original, selección explícita tras habilitar Experimental |
| Herramientas MIDI | Consulta de dirección completa, envío hexadecimal revisado y registro exportable |
| Configuración | Modelo persistido con borrador privado; los dispositivos se vuelven a elegir al conectar |

Las escrituras de memoria se bloquean en CT-X700/800. Cuatro respuestas DSP no
certifican cuatro efectos simultáneos. La exportación TON para CT-X700/800 sigue
siendo experimental; las direcciones 200–202 no respondieron en la captura
histórica. Android detiene la exportación si falta un campo necesario en vez de
rellenarlo. Las capturas históricas nunca completan una exportación actual.

Una transferencia fallida o cancelada puede haber enviado parte de los cambios.
No se afirma éxito cuando falta un ACK o hay CRC incorrecto. El registro permite
revisar el intercambio; vuelva a sincronizar antes de continuar. Las operaciones
de memoria ofrecen confirmación y copias ZIP; no hay deshacer físico automático.

## Construir y verificar en Windows

Desde la raíz del proyecto:

```powershell
.\android\tools\build-windows.ps1
```

El script acepta `-JdkPath` y `-SdkPath`, o usa `JAVA_HOME` y `ANDROID_HOME`.
En esta instalación también localiza las herramientas bajo
`Documents/Codex/Soporte/Herramientas/Android`. Restaura las variables al terminar.
Incluye el diagnóstico de la anomalía local de canales Unix de Java y sólo
prepara su alternativa TCP cuando coincide el fallo conocido; no cambia el JDK
instalado ni añade esa corrección a la APK.

Equivalente en un Windows con JDK/SDK ya configurados:

```powershell
cd android
.\gradlew.bat --no-daemon :app:assembleDebug :app:testDebugUnitTest :app:lintDebug
```

Salida: `app/build/outputs/apk/debug/app-debug.apk`. Los tests locales incluyen
motor puro y framework Android simulado con Robolectric en API 28 y 35. Las
dependencias Robolectric sólo se usan en los tests, no en la APK.

Con un teléfono de pruebas conectado por ADB, se pueden ejecutar además:

```powershell
.\android\tools\build-windows.ps1 -Tasks ':app:connectedDebugAndroidTest'
```

Estos tests instrumentados inspeccionan controles nativos; tampoco certifican
por sí solos la experiencia hablada. ADB y depuración USB sólo son necesarios
para esta ruta de desarrollo, no para conectar el teclado al teléfono.

## Actualizar catálogos y oráculos

Los assets y fixtures están incluidos; compilar Android no requiere Python.
Si se modifican las definiciones de escritorio, ejecutar con su entorno Python:

```powershell
.\.venv\Scripts\python.exe tools\export_android_assets.py
.\.venv\Scripts\python.exe tools\generate_android_oracle.py
```

El primer script no abre dispositivos. El segundo usa servicios sustituidos para
construir respuestas sintéticas y referencias de equivalencia con Python.

## Procedencia

Conserva la licencia del proyecto de escritorio y el aviso MIT de Tone Tyrant de
michgz para el código derivado de protocolo y TON. Los textos se incluyen en
`app/src/main/assets`, en las entregas y en Ayuda. El icono vectorial Android se
ha creado para este portado; no utiliza los iconos de escritorio de terceros.
La entrega incluye un ZIP con las fuentes correspondientes y scripts de
construcción. No incluye claves de firma, entornos locales ni datos privados.
