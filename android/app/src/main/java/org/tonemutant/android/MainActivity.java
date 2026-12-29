package org.tonemutant.android;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.content.res.TypedArray;
import android.hardware.usb.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.InputType;
import android.view.*;
import android.view.inputmethod.EditorInfo;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.function.*;

/** All interactive elements are framework Views, with their native accessibility actions. */
public final class MainActivity extends Activity {
    private ToneApp app;
    private Engine engine;
    private LinearLayout root, body;
    private ScrollView scroll;
    private TextView status;
    private ProgressBar progress;
    private Button syncButton, cancel;
    private Spinner navigation;
    private int page = 0, shownEffect = -1;
    private String renderedModel = "";
    private boolean renderedSpanish;
    private int renderedDeviceGen = -1;
    private int primaryTextColor = 0xff172b3a;
    private final List<Runnable> bindings = new ArrayList<>();
    private TextView outputNotice;
    private int loadMode;
    private int fileTone = 801;
    private static final int OPEN = 10, SAVE = 11;

    private static String[] pages() {
        return new String[]{
            I18n.t("Conexión y diagnóstico", "Connection & diagnostics"),
            I18n.t("Tono principal", "Main tone"),
            I18n.t("Avanzados", "Advanced"),
            "DSP 1", "DSP 2", "DSP 3", "DSP 4",
            I18n.t("Mezclador", "Mixer"),
            I18n.t("Archivos JSON y TON", "JSON & TON files"),
            I18n.t("Memoria del teclado", "Keyboard memory"),
            "Experimental",
            I18n.t("MIDI y registro", "MIDI & log"),
            I18n.t("Conversor Yamaha STY", "Yamaha STY converter"),
            I18n.t("Ritmos AC7 y USB", "AC7 & USB rhythms"),
            I18n.t("Bancos RBK", "RBK registration banks"),
            I18n.t("Ayuda y licencias", "Help & licenses")
        };
    }

    @Override
    public void onCreate(Bundle saved) {
        super.onCreate(saved);
        app = (ToneApp) getApplication();
        engine = app.engine;
        primaryTextColor = resolvePrimaryTextColor();
        renderedSpanish = I18n.isSpanish();
        if (saved != null) {
            page = saved.getInt("page", 0);
            loadMode = saved.getInt("loadMode", 0);
            fileTone = saved.getInt("fileTone", 801);
        }
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(12), dp(4), dp(12), 0);
        // Android 15/16 edge-to-edge: apply system bar and IME insets dynamically.
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets ins = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
                v.setPadding(dp(12) + ins.left, dp(4) + ins.top, dp(12) + ins.right, ins.bottom);
            } else {
                applyLegacyInsets(v, insets);
            }
            return insets;
        });

        TextView title = new TextView(this);
        title.setText(R.string.app_name);
        title.setTextSize(23);
        heading(title);
        root.addView(title);

        navigation = new Spinner(this);
        navigation.setId(View.generateViewId());
        navigation.setTag("section_spinner");
        navigation.setContentDescription(I18n.t("Sección de Tone Mutant", "Tone Mutant section"));
        navigation.setMinimumHeight(dp(48));
        navigation.setAdapter(adapter(Arrays.asList(pages())));
        root.addView(navigation);
        navigation.setSelection(page);
        navigation.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            public void onNothingSelected(AdapterView<?> p) {}
            public void onItemSelected(AdapterView<?> p, View v, int position, long id) {
                if (page != position || body == null) {
                    page = position;
                    render();
                }
            }
        });

        status = new TextView(this);
        status.setTextSize(16);
        status.setTextIsSelectable(true);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(status);

        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setIndeterminate(true);
        progress.setContentDescription(I18n.t("Operación MIDI en curso", "MIDI operation in progress"));
        root.addView(progress, new LinearLayout.LayoutParams(-1, dp(6)));

        LinearLayout actions = row(root);
        syncButton = button(actions, I18n.t("Sincronizar", "Sync"), () -> run(I18n.t("Leer el teclado", "Read keyboard"), () -> engine.sync()));
        syncButton.setContentDescription(I18n.t("Sincronizar: leer los parámetros actuales del teclado", "Sync: read current keyboard parameters"));
        cancel = button(actions, I18n.t("Cancelar operación", "Cancel operation"), () -> app.cancel());

        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(0, dp(8), 0, dp(24));
        scroll.addView(body);
        setContentView(root);
        render();
        refresh();
    }

    @SuppressWarnings("deprecation")
    private void applyLegacyInsets(View v, WindowInsets insets) {
        v.setPadding(
            dp(12) + insets.getSystemWindowInsetLeft(),
            dp(4) + insets.getSystemWindowInsetTop(),
            dp(12) + insets.getSystemWindowInsetRight(),
            insets.getSystemWindowInsetBottom()
        );
    }

    private int resolvePrimaryTextColor() {
        TypedArray a = obtainStyledAttributes(new int[]{android.R.attr.textColorPrimary});
        int color = a.getColor(0, 0xff172b3a);
        a.recycle();
        return color;
    }

    @Override
    protected void onStart() {
        super.onStart();
        app.listener = this::refresh;
        refresh();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (UsbManager.ACTION_USB_DEVICE_ATTACHED.equals(intent.getAction())) {
            app.deviceGeneration++;
            app.status = I18n.t(
                "Dispositivo USB MIDI conectado. Actualice los puertos y elija Conectar; después Sincronizar.",
                "USB MIDI device attached. Refresh ports and tap Connect, then Sync."
            );
            refresh();
        }
    }

    @Override
    protected void onStop() {
        if (app.listener != null) app.listener = null;
        super.onStop();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        out.putInt("page", page);
        out.putInt("loadMode", loadMode);
        out.putInt("fileTone", fileTone);
        super.onSaveInstanceState(out);
    }

    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }
    private void heading(TextView v) { if (Build.VERSION.SDK_INT >= 28) v.setAccessibilityHeading(true); }

    private TextView text(LinearLayout parent, String value) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextSize(16);
        t.setPadding(0, dp(7), 0, dp(7));
        t.setTextColor(primaryTextColor);
        parent.addView(t);
        return t;
    }

    private TextView heading(String value) {
        TextView t = text(body, value);
        t.setTextSize(21);
        heading(t);
        return t;
    }

    private LinearLayout row(LinearLayout parent) {
        LinearLayout r = new LinearLayout(this);
        r.setOrientation(LinearLayout.HORIZONTAL);
        parent.addView(r);
        return r;
    }

    private Button button(LinearLayout parent, String name, Runnable action) {
        Button b = new Button(this);
        b.setText(name);
        b.setAllCaps(false);
        b.setMinHeight(dp(48));
        b.setMinimumHeight(dp(48));
        parent.addView(b, parent.getOrientation() == LinearLayout.HORIZONTAL
            ? new LinearLayout.LayoutParams(0, -2, 1)
            : new LinearLayout.LayoutParams(-1, -2));
        b.setOnClickListener(v -> guard(action));
        return b;
    }

    private void guard(Runnable r) {
        try { r.run(); }
        catch (Exception e) { error(e.getMessage()); }
    }

    private void error(String value) {
        app.status = "Error: " + value;
        refresh();
        new AlertDialog.Builder(this)
            .setTitle(I18n.t("No se pudo completar", "Could not complete"))
            .setMessage(value)
            .setPositiveButton(I18n.t("Aceptar", "OK"), null)
            .show();
    }

    private void run(String label, ToneApp.Work action) {
        app.run(label, action);
        refresh();
    }

    private ArrayAdapter<String> adapter(List<?> values) {
        List<String> labels = new ArrayList<>();
        for (Object value : values) labels.add(value.toString());
        ArrayAdapter<String> a = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, labels);
        a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        return a;
    }

    private Spinner spinner(LinearLayout parent, String label, List<?> choices, int selected) {
        TextView t = text(parent, label);
        Spinner s = new Spinner(this);
        s.setId(View.generateViewId());
        t.setLabelFor(s.getId());
        s.setMinimumHeight(dp(48));
        s.setAdapter(adapter(choices));
        if (selected >= 0 && selected < choices.size()) s.setSelection(selected);
        parent.addView(s);
        return s;
    }

    private EditText edit(LinearLayout parent, String label, String value, boolean numeric) {
        TextView t = text(parent, label);
        EditText e = new EditText(this);
        e.setId(View.generateViewId());
        t.setLabelFor(e.getId());
        e.setText(value);
        e.setTextSize(18);
        e.setMinHeight(dp(48));
        e.setSingleLine(true);
        e.setInputType(numeric ? InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_SIGNED : InputType.TYPE_CLASS_TEXT);
        e.setImeOptions(EditorInfo.IME_ACTION_DONE);
        parent.addView(e);
        return e;
    }

    private CheckBox check(LinearLayout parent, String label, boolean selected) {
        CheckBox c = new CheckBox(this);
        c.setId(View.generateViewId());
        c.setText(label);
        c.setChecked(selected);
        c.setMinHeight(dp(48));
        c.setMinimumHeight(dp(48));
        parent.addView(c);
        return c;
    }

    private void confirm(String title, String detail, Runnable action) {
        new AlertDialog.Builder(this)
            .setTitle(title)
            .setMessage(detail)
            .setPositiveButton(I18n.t("Continuar", "Continue"), (d, w) -> guard(action))
            .setNegativeButton(I18n.t("Cancelar", "Cancel"), null)
            .show();
    }

    private void idle() {
        if (app.busy.get()) {
            throw new IllegalStateException(I18n.t("Espere o cancele la operación MIDI en curso", "Wait for or cancel the current MIDI operation"));
        }
    }

    private void updateChromeLanguage() {
        renderedSpanish = I18n.isSpanish();
        navigation.setContentDescription(I18n.t("Sección de Tone Mutant", "Tone Mutant section"));
        navigation.setAdapter(adapter(Arrays.asList(pages())));
        navigation.setSelection(page);
        progress.setContentDescription(I18n.t("Operación MIDI en curso", "MIDI operation in progress"));
        syncButton.setText(I18n.t("Sincronizar", "Sync"));
        syncButton.setContentDescription(I18n.t("Sincronizar: leer los parámetros actuales del teclado", "Sync: read current keyboard parameters"));
        cancel.setText(I18n.t("Cancelar operación", "Cancel operation"));
    }

    private void render() {
        if (body == null) return;
        bindings.clear();
        body.removeAllViews();
        shownEffect = -1;
        renderedModel = engine.state.model;
        renderedDeviceGen = app.deviceGeneration;
        heading(pages()[page]);
        switch (page) {
            case 0: connection(); break;
            case 1: mainTone(); break;
            case 2: advanced(); break;
            case 3: case 4: case 5: case 6: dsp(page - 3); break;
            case 7: mixer(); break;
            case 8: files(); break;
            case 9: memory(); break;
            case 10: experimental(); break;
            case 11: midi(); break;
            case 12: CtxStudioUi.renderStyConverter(studioHost()); break;
            case 13: CtxStudioUi.renderAc7AndUsb(studioHost()); break;
            case 14: CtxStudioUi.renderRbk(studioHost()); break;
            default: help();
        }
        if (scroll != null) scroll.scrollTo(0, 0);
        refresh();
    }

    private CtxStudioUi.Host studioHost() {
        return new CtxStudioUi.Host() {
            public ToneApp app() { return app; }
            public Engine engine() { return engine; }
            public LinearLayout body() { return body; }
            public TextView text(LinearLayout p, String v) { return MainActivity.this.text(p, v); }
            public TextView heading(String v) { return MainActivity.this.heading(v); }
            public Button button(LinearLayout p, String n, Runnable a) { return MainActivity.this.button(p, n, a); }
            public Spinner spinner(LinearLayout p, String l, List<?> c, int s) { return MainActivity.this.spinner(p, l, c, s); }
            public EditText edit(LinearLayout p, String l, String v, boolean n) { return MainActivity.this.edit(p, l, v, n); }
            public CheckBox check(LinearLayout p, String l, boolean s) { return MainActivity.this.check(p, l, s); }
            public void confirm(String t, String d, Runnable a) { MainActivity.this.confirm(t, d, a); }
            public void run(String l, ToneApp.Work a) { MainActivity.this.run(l, a); }
            public void openDoc(int m, String mime) { MainActivity.this.open(m, mime); }
            public void savePrepared() { MainActivity.this.savePreparedDoc(); }
            public void showText(String t, String c) { MainActivity.this.showText(t, c); }
            public void refreshUi() { MainActivity.this.render(); }
        };
    }

    private void savePreparedDoc() {
        idle();
        if (app.output == null) {
            error(I18n.t("No hay ningún archivo preparado para guardar", "No file prepared to save"));
            return;
        }
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType(app.outputMime)
            .putExtra(Intent.EXTRA_TITLE, app.outputName);
        startActivityForResult(intent, SAVE);
    }

    private void refresh() {
        if (status == null) return;
        status.setText(app.status);
        boolean busy = app.busy.get();
        progress.setVisibility(busy ? View.VISIBLE : View.GONE);
        cancel.setVisibility(busy ? View.VISIBLE : View.GONE);
        if (renderedSpanish != I18n.isSpanish()) {
            updateChromeLanguage();
            render();
            return;
        }
        if (!renderedModel.equals(engine.state.model)) { render(); return; }
        if (page == 0 && renderedDeviceGen != app.deviceGeneration) { render(); return; }
        if (page >= 3 && page <= 6 && shownEffect != engine.state.dsp[page - 3].id) { render(); return; }
        synchronized (engine) {
            for (Runnable binding : new ArrayList<>(bindings)) binding.run();
        }
    }

    private void connection() {
        text(body, I18n.t(
            "Seleccione el modelo y los dos puertos. Abrir la conexión no cambia los ajustes del teclado.",
            "Select the model and both MIDI ports. Opening the connection does not change keyboard settings."
        ));
        Spinner model = spinner(body, I18n.t("Modelo Casio", "Casio model"), engine.catalog.models, engine.catalog.models.indexOf(engine.state.model));
        button(body, I18n.t("Usar modelo seleccionado", "Use selected model"), () -> {
            idle();
            engine.model(engine.catalog.models.get(model.getSelectedItemPosition()));
            app.saveDraft();
            render();
        });

        List<String> langChoices = Arrays.asList(I18n.t("Automático (sistema)", "Auto (system)"), "Español", "English");
        String[] langCodes = {I18n.MODE_AUTO, I18n.MODE_ES, I18n.MODE_EN};
        int langIdx = I18n.MODE_ES.equals(I18n.getMode()) ? 1 : I18n.MODE_EN.equals(I18n.getMode()) ? 2 : 0;
        Spinner langSpinner = spinner(body, I18n.t("Idioma / Language", "Language / Idioma"), langChoices, langIdx);
        button(body, I18n.t("Aplicar idioma", "Apply language"), () -> {
            String selectedMode = langCodes[langSpinner.getSelectedItemPosition()];
            app.setLanguage(selectedMode);
            app.status = I18n.t("Idioma actualizado a español", "Language updated to English");
            updateChromeLanguage();
            render();
        });

        CheckBox liveBox = check(body, I18n.t(
            "Envío inmediato al ajustar controles (desactivado por defecto para TalkBack)",
            "Live send while adjusting controls (off by default for TalkBack)"
        ), app.liveSend);
        liveBox.setOnCheckedChangeListener((btn, checked) -> app.setLiveSend(checked));

        List<AndroidMidi.Port> inputs = app.transport.ports(true);
        List<AndroidMidi.Port> outputs = app.transport.ports(false);
        int preferredIn = AndroidMidi.preferredIndex(inputs, app.lastInPort);
        int preferredOut = AndroidMidi.preferredIndex(outputs, app.lastOutPort);
        Spinner in = spinner(body, I18n.t("Entrada a la aplicación: datos que envía el teclado", "App input: data sent by the keyboard"), inputs, preferredIn);
        Spinner out = spinner(body, I18n.t("Salida de la aplicación: datos que recibe el teclado", "App output: data received by the keyboard"), outputs, preferredOut);
        button(body, I18n.t("Actualizar lista de dispositivos", "Refresh device list"), this::render);
        button(body, I18n.t("Conectar puertos MIDI", "Connect MIDI ports"), () -> {
            idle();
            if (inputs.isEmpty() || outputs.isEmpty()) { showDiagnostics(); return; }
            int inPos = in.getSelectedItemPosition(), outPos = out.getSelectedItemPosition();
            if (inPos < 0 || inPos >= inputs.size() || outPos < 0 || outPos >= outputs.size()) {
                throw new IllegalStateException(I18n.t("Seleccione los puertos MIDI de entrada y salida", "Select MIDI input and output ports"));
            }
            AndroidMidi.Port inPort = inputs.get(inPos), outPort = outputs.get(outPos);
            app.savePorts(inPort.label, outPort.label);
            app.transport.open(inPort, outPort);
        });
        button(body, I18n.t("Desconectar MIDI", "Disconnect MIDI"), () -> {
            app.cancel();
            app.transport.close();
            app.status = I18n.t("MIDI desconectado", "MIDI disconnected");
            refresh();
        });
        button(body, I18n.t("Diagnosticar conexión USB y MIDI", "Diagnose USB & MIDI connection"), this::showDiagnostics);
        button(body, I18n.t("Abrir ajustes de Android", "Open Android settings"), () -> startActivity(new Intent(Settings.ACTION_SETTINGS)));
        text(body, connectionHelp());
    }

    private String connectionHelp() {
        return I18n.t(
            "Conexión USB: encienda el Casio y conecte su puerto USB TO HOST al teléfono con un cable de datos y un adaptador OTG adecuado. El teléfono actúa como host USB. Si su teléfono tiene un interruptor OTG, actívelo en sus ajustes de conexiones; el nombre varía según el fabricante.\n\nSi Android presenta un diálogo de acceso o de apertura con una aplicación MIDI, permita el acceso o elija Tone Mutant. Después vuelva aquí y actualice la lista de dispositivos. La app usa el servicio MIDI del sistema; no exige acceso general a archivos ni depuración USB.\n\nLa opción «Usar USB para MIDI» que algunos teléfonos muestran sirve para presentar el teléfono como dispositivo MIDI a otro host. No suele ser necesaria para controlar directamente un teclado USB desde el teléfono.\n\nSi no aparece el Casio, pruebe otro cable de datos o adaptador, confirme compatibilidad USB host/OTG y mantenga el teclado alimentado con su propia fuente. Un concentrador alimentado puede ayudar si el teléfono limita la energía. Cuando aparezca, seleccione entrada y salida y pulse Conectar; luego Sincronizar.\n\nSi hay puertos pero no respuestas SysEx, revise el modelo, los puertos y que otra aplicación no esté usando el teclado. Los cambios se transmiten por MIDI; el sonido sigue saliendo del Casio.",
            "USB Connection: turn on the Casio and connect its USB TO HOST port to your phone using a data cable and OTG adapter. The phone acts as the USB host. If your phone has an OTG toggle in connection settings, enable it.\n\nIf Android prompts for USB/MIDI access, allow access or choose Tone Mutant, then refresh the device list. The app uses Android's system MIDI service and needs no broad file permission or USB debugging.\n\nThe system 'Use USB for MIDI' option usually presents the phone as a peripheral to a computer, which is not needed when the phone controls a Casio keyboard.\n\nIf the Casio does not appear, try another data cable/adapter, check USB host/OTG support, and power the keyboard with its adapter. Once ports appear, choose input and output, tap Connect, then Sync.\n\nIf ports open without SysEx replies, verify the model, port selection, and that no other app holds the device. Changes are sent over MIDI; audio still comes from the Casio."
        );
    }

    private String diagnostics() {
        PackageManager pm = getPackageManager();
        StringBuilder s = new StringBuilder(I18n.f(
            "Android %s (API %d)\nArquitecturas del teléfono: %s\nAPK universal Java: apta para procesos de 32 y 64 bits; sin bibliotecas .so.\n",
            "Android %s (API %d)\nDevice ABIs: %s\nUniversal Java APK: supports 32- and 64-bit processes; no .so libraries.\n",
            Build.VERSION.RELEASE, Build.VERSION.SDK_INT, android.text.TextUtils.join(", ", Build.SUPPORTED_ABIS)
        ));
        boolean midi = pm.hasSystemFeature(PackageManager.FEATURE_MIDI);
        boolean host = pm.hasSystemFeature(PackageManager.FEATURE_USB_HOST);
        s.append(I18n.t("Servicio MIDI declarado: ", "Declared MIDI feature: ")).append(midi ? I18n.t("sí", "yes") : "no").append('\n');
        s.append(I18n.t("USB host declarado: ", "Declared USB host feature: ")).append(host ? I18n.t("sí", "yes") : "no").append('\n');
        UsbManager usb = (UsbManager) getSystemService(USB_SERVICE);
        int devices = usb == null ? 0 : usb.getDeviceList().size();
        s.append(I18n.t("Dispositivos USB detectados: ", "Detected USB devices: ")).append(devices).append('\n');
        if (usb != null) {
            for (UsbDevice d : usb.getDeviceList().values()) {
                s.append("USB: ").append(d.getProductName() == null ? d.getDeviceName() : d.getProductName())
                    .append("; ").append(I18n.t("interfaces: ", "interfaces: ")).append(d.getInterfaceCount()).append('\n');
            }
        }
        int ins = app.transport.ports(true).size(), outs = app.transport.ports(false).size();
        s.append(I18n.t("Puertos hacia la aplicación: ", "Ports into app: ")).append(ins).append('\n');
        s.append(I18n.t("Puertos hacia el teclado: ", "Ports to keyboard: ")).append(outs).append('\n');
        s.append(I18n.t("Conexión abierta: ", "Connection open: ")).append(app.transport.connected() ? I18n.t("sí", "yes") : "no");
        if (!host) s.append('\n').append(I18n.t("Aviso: Android no declara USB host. Confirme la compatibilidad OTG del teléfono.", "Warning: Android does not declare USB host. Confirm phone OTG support."));
        if (!midi) s.append('\n').append(I18n.t("Aviso: Android no declara soporte MIDI; el fabricante puede no ofrecer el servicio necesario.", "Warning: Android does not declare MIDI support; the vendor may omit the service."));
        if (devices == 0) s.append('\n').append(I18n.t("No se detecta USB: revise OTG, cable de datos, alimentación y conexión física.", "No USB detected: check OTG, data cable, power, and physical connection."));
        else if (ins == 0 || outs == 0) s.append('\n').append(I18n.t("Hay dispositivos USB pero no ambos puertos MIDI. Confirme que usa USB TO HOST y un dispositivo MIDI compatible.", "USB devices exist without both MIDI ports. Check USB TO HOST and MIDI compatibility."));
        else if (!app.transport.connected()) s.append('\n').append(I18n.t("Ya hay puertos MIDI disponibles. Selecciónelos y pulse Conectar puertos MIDI.", "MIDI ports are available. Select them and tap Connect MIDI ports."));
        else s.append('\n').append(I18n.t("Pulse Sincronizar para comprobar una respuesta real del teclado.", "Tap Sync to verify a live response from the keyboard."));
        return s.toString();
    }

    private void showDiagnostics() {
        String report = diagnostics();
        app.appendLog(report);
        new AlertDialog.Builder(this)
            .setTitle(I18n.t("Diagnóstico MIDI", "MIDI diagnostics"))
            .setMessage(report)
            .setPositiveButton(I18n.t("Aceptar", "OK"), null)
            .setNeutralButton(I18n.t("Ajustes Android", "Android settings"), (d, w) -> startActivity(new Intent(Settings.ACTION_SETTINGS)))
            .show();
    }

    private void mainTone() {
        text(body, I18n.t("Modelo: ", "Model: ") + engine.state.model);
        TextView tone = text(body, "");
        bindings.add(() -> tone.setText(getString(
            R.string.tone_info,
            I18n.t("Tono base", "Parent tone"),
            engine.state.parent == null ? I18n.t("sin identificar", "unidentified") : engine.state.parent.toString(),
            I18n.t("Nombre", "Name"),
            engine.state.name
        )));
        EditText name = edit(body, I18n.t("Nombre para guardar el tono", "Tone name for saving"), engine.state.name, false);
        button(body, I18n.t("Conservar nombre", "Keep name"), () -> {
            idle();
            engine.state.name = name.getText().toString();
            app.saveDraft();
            refresh();
        });
        button(body, I18n.t("Generar nombre aleatorio", "Generate random name"), () -> {
            idle();
            String value = "T" + Long.toString(new Random().nextLong() & 0x7fffffffL, 36);
            engine.state.name = value.substring(0, Math.min(8, value.length()));
            name.setText(engine.state.name);
            app.saveDraft();
            refresh();
        });
        instrumentPicker(0, false);
        text(body, I18n.t(
            "Las barras y campos preparan un valor; pulse Enviar en cada parámetro para aplicarlo. «Sin lectura actual» indica que falta una respuesta o que el valor enviado aún no fue confirmado.",
            "Sliders and fields stage a value; tap Send on each parameter to apply it. 'No current reading' means no reply has arrived or a sent value is unconfirmed."
        ));
        for (Catalog.Param p : engine.catalog.main) {
            param(p, () -> engine.state.value(p), () -> engine.state.known.contains(p.key()),
                value -> run(I18n.t("Enviar ", "Send ") + p.label(), () -> engine.parameter(p, value, false)), true);
        }
        button(body, I18n.t("Aleatorizar parámetros principales", "Randomize main parameters"), () ->
            confirm(I18n.t("Aleatorizar parámetros", "Randomize parameters"),
                I18n.t("Cambiará los 14 parámetros principales del tono actual.", "This will change all 14 main parameters of the current tone."),
                () -> run(I18n.t("Aleatorizar principales", "Randomize main"), () -> engine.randomMain())));
        button(body, I18n.t("Aleatorizar tono y efectos", "Randomize tone and effects"), () ->
            confirm(I18n.t("Aleatorizar tono y DSP", "Randomize tone and DSP"),
                I18n.t("Cambiará parámetros principales y elegirá uno o dos efectos. Puede ser necesario ajustar el volumen.", "This will change main parameters and pick one or two effects. You may need to adjust volume."),
                () -> run(I18n.t("Aleatorizar tono", "Randomize tone"), () -> engine.randomTone())));
        addUndoButton();
    }

    private void addUndoButton() {
        Button undoBtn = button(body, I18n.t("Deshacer / Alternar A-B", "Undo / A-B toggle"), () ->
            confirm(I18n.t("Restaurar estado anterior", "Restore previous state"),
                I18n.t("Enviará el tono anterior al teclado y guardará el actual para alternar A/B.", "Sends the previous tone state to the keyboard and keeps the current one for A/B toggling."),
                () -> run(I18n.t("Deshacer cambio", "Undo change"), () -> engine.undo())));
        bindings.add(() -> undoBtn.setEnabled(engine.canUndo()));
    }

    private void instrumentPicker(int layer, boolean calibration) {
        EditText query = edit(body,
            calibration ? I18n.t("Buscar tono de calibración", "Search calibration tone") : I18n.t("Buscar tono por nombre o número", "Search tone by name or number"),
            "", false);
        button(body, calibration ? I18n.t("Buscar calibración", "Search calibration") : I18n.t("Buscar tonos", "Search tones"), () -> {
            List<Catalog.Instrument> matches = new ArrayList<>();
            String needle = query.getText().toString().trim().toLowerCase(Locale.ROOT);
            try {
                if (calibration) {
                    JSONArray a = engine.catalog.data.getJSONArray("calibration");
                    for (int i = 0; i < a.length(); i++) {
                        JSONObject item = a.getJSONObject(i);
                        String calName = I18n.isSpanish() ? item.optString("label", item.getString("name")) : item.optString("label_en", item.getString("name"));
                        matches.add(new Catalog.Instrument(new JSONObject(item.toString()).put("name", calName)));
                    }
                } else {
                    matches = engine.catalog.instruments(engine.state.model);
                }
            } catch (JSONException e) {
                throw new IllegalArgumentException(e);
            }
            List<Catalog.Instrument> result = new ArrayList<>();
            for (Catalog.Instrument i : matches) {
                if (needle.isEmpty() || i.toString().toLowerCase(Locale.ROOT).contains(needle)) result.add(i);
            }
            if (result.isEmpty()) {
                app.status = I18n.t("No se encontraron tonos", "No tones found");
                refresh();
                return;
            }
            String[] labels = new String[result.size()];
            for (int i = 0; i < labels.length; i++) labels[i] = result.get(i).toString();
            new AlertDialog.Builder(this)
                .setTitle(I18n.f("Seleccionar tono · capa %d", "Select tone · layer %d", layer + 1))
                .setItems(labels, (d, index) -> {
                    Catalog.Instrument selected = result.get(index);
                    confirm(I18n.t("Seleccionar ", "Select ") + selected,
                        I18n.f("Se cambiará el instrumento de la capa %d%s.", "Changes the instrument for layer %d%s.",
                            layer + 1, calibration ? I18n.t(". Tono de calibración experimental", " (experimental calibration tone)") : ""),
                        () -> run(I18n.t("Seleccionar tono", "Select tone"), () -> {
                            if (calibration && !engine.experimental) {
                                throw new IllegalStateException(I18n.t("Habilite edición experimental", "Enable experimental editing"));
                            }
                            engine.select(layer, selected.id, calibration);
                        }));
                })
                .setNegativeButton(I18n.t("Cancelar", "Cancel"), null)
                .show();
        });
    }

    private void advanced() {
        text(body, I18n.t(
            "Ajustes documentados del tono. Los diez controles en investigación están en Experimental.",
            "Documented tone settings. The ten controls under investigation are in Experimental."
        ));
        for (Catalog.Param p : engine.catalog.advanced) {
            if (!p.experimental()) {
                param(p, () -> engine.state.value(p), () -> engine.state.known.contains(p.key()),
                    v -> run(I18n.t("Enviar ", "Send ") + p.label(), () -> engine.parameter(p, v, true)), true);
            }
        }
    }

    private void param(Catalog.Param p, IntSupplier getter, BooleanSupplier known, IntConsumer send, boolean enabled) {
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(4), dp(10), dp(4), dp(10));
        body.addView(panel);
        String pLabel = p.label();
        TextView label = text(panel, pLabel);
        heading(label);
        TextView state = text(panel, "");
        final int[] last = {Integer.MIN_VALUE};
        final Runnable[] update = {() -> {}};
        int current = getter.getAsInt();
        if (p.combo()) {
            boolean binary = p.choices.length() == 2 && p.choices.optString(0).equals("OFF") && p.choices.optString(1).equals("ON");
            if (binary) {
                CheckBox c = check(panel, pLabel, current == 1);
                c.setEnabled(enabled);
                label.setLabelFor(c.getId());
                button(panel, I18n.t("Enviar ", "Send ") + pLabel, () -> send.accept(c.isChecked() ? 1 : 0)).setEnabled(enabled);
                update[0] = () -> c.setChecked(getter.getAsInt() == 1);
            } else {
                List<String> choices = new ArrayList<>();
                for (int i = 0; i <= p.max(engine.state.model); i++) choices.add(p.display(i, engine.catalog, engine.state.model));
                Spinner s = spinner(panel, I18n.t("Valor de ", "Value of ") + pLabel, choices, current);
                s.setEnabled(enabled);
                button(panel, I18n.t("Enviar ", "Send ") + pLabel, () -> send.accept(s.getSelectedItemPosition())).setEnabled(enabled);
                update[0] = () -> s.setSelection(p.clamp(getter.getAsInt(), engine.state.model));
            }
        } else {
            int minimum = p.min(engine.state.model), maximum = p.max(engine.state.model);
            SeekBar seek = new SeekBar(this);
            seek.setId(View.generateViewId());
            seek.setContentDescription(I18n.f("%s, de %d a %d", "%s, from %d to %d", pLabel, minimum, maximum));
            seek.setMax(maximum - minimum);
            seek.setProgress(current - minimum);
            if (Build.VERSION.SDK_INT >= 30) seek.setStateDescription(Integer.toString(current));
            seek.setMinimumHeight(dp(48));
            seek.setEnabled(enabled);
            panel.addView(seek);
            label.setLabelFor(seek.getId());
            EditText value = edit(panel, I18n.t("Valor numérico de ", "Numeric value of ") + pLabel, Integer.toString(current), true);
            value.setEnabled(enabled);
            final Runnable[] pendingLive = new Runnable[1];
            Runnable scheduleLive = () -> {
                if (!app.liveSend || !app.transport.connected()) return;
                int v = p.clamp(parseVal(value, getter.getAsInt()), engine.state.model);
                if (pendingLive[0] != null) app.main.removeCallbacks(pendingLive[0]);
                pendingLive[0] = () -> {
                    if (app.liveSend && app.transport.connected() && !app.busy.get()) {
                        send.accept(v);
                    }
                };
                app.main.postDelayed(pendingLive[0], 200);
            };
            seek.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
                public void onStartTrackingTouch(SeekBar s) {}
                public void onStopTrackingTouch(SeekBar s) {
                    if (app.liveSend && app.transport.connected() && !app.busy.get()) {
                        send.accept(s.getProgress() + minimum);
                    }
                }
                public void onProgressChanged(SeekBar s, int n, boolean user) {
                    if (user) {
                        value.setText(getString(R.string.number, n + minimum));
                        if (Build.VERSION.SDK_INT >= 30) s.setStateDescription(Integer.toString(n + minimum));
                    }
                }
            });
            LinearLayout controls = row(panel);
            Button decBtn = button(controls, I18n.t("Reducir", "Decrease"), () -> {
                int v = p.clamp(parseVal(value, getter.getAsInt()), engine.state.model);
                v = Math.max(minimum, v - 1);
                value.setText(getString(R.string.number, v));
                seek.setProgress(v - minimum);
                if (Build.VERSION.SDK_INT >= 30) seek.setStateDescription(Integer.toString(v));
                scheduleLive.run();
            });
            decBtn.setEnabled(enabled);
            Button incBtn = button(controls, I18n.t("Aumentar", "Increase"), () -> {
                int v = p.clamp(parseVal(value, getter.getAsInt()), engine.state.model);
                v = Math.min(maximum, v + 1);
                value.setText(getString(R.string.number, v));
                seek.setProgress(v - minimum);
                if (Build.VERSION.SDK_INT >= 30) seek.setStateDescription(Integer.toString(v));
                scheduleLive.run();
            });
            incBtn.setEnabled(enabled);
            decBtn.setContentDescription(I18n.t("Reducir ", "Decrease ") + pLabel);
            incBtn.setContentDescription(I18n.t("Aumentar ", "Increase ") + pLabel);
            button(panel, I18n.t("Enviar ", "Send ") + pLabel, () -> {
                int v = parseVal(value, Integer.MIN_VALUE);
                if (v == Integer.MIN_VALUE) {
                    throw new IllegalArgumentException(I18n.t("Introduzca un valor numérico para ", "Enter a numeric value for ") + pLabel);
                }
                p.validate(v, engine.state.model);
                send.accept(v);
            }).setEnabled(enabled);
            update[0] = () -> {
                if (!value.hasFocus() && !seek.isPressed()) {
                    int v = getter.getAsInt();
                    seek.setProgress(v - minimum);
                    value.setText(getString(R.string.number, v));
                    if (Build.VERSION.SDK_INT >= 30) seek.setStateDescription(Integer.toString(v));
                }
            };
        }
        button(panel, I18n.t("Ayuda: ", "Help: ") + pLabel, () ->
            new AlertDialog.Builder(this).setTitle(pLabel).setMessage(p.help()).setPositiveButton(I18n.t("Aceptar", "OK"), null).show());
        bindings.add(() -> {
            int v = getter.getAsInt();
            state.setText(getString(
                R.string.value_status,
                I18n.t("Valor", "Value"),
                p.display(v, engine.catalog, engine.state.model),
                known.getAsBoolean() ? I18n.t("leído del teclado", "read from keyboard") : I18n.t("sin lectura actual", "no current reading")
            ));
            if (last[0] != v) {
                last[0] = v;
                update[0].run();
            }
        });
    }

    private void dsp(int slot) {
        ToneState.Dsp d = engine.state.dsp[slot];
        shownEffect = d.id;
        Catalog.Effect selected = engine.catalog.effect(d.id);
        text(body, I18n.t(
            "Las cuatro ranuras se conservan por compatibilidad. Su presencia no demuestra que cada modelo pueda usar cuatro efectos a la vez.",
            "All four slots are kept for compatibility. Their presence does not guarantee that every model runs four effects simultaneously."
        ));
        if (d.id != 0 && d.id != 16383 && selected == null) {
            text(body, I18n.f(
                "ID de efecto recibido sin definición: %d. Consulte el registro; no se sustituye automáticamente.",
                "Received undefined effect ID: %d. Check the log; it is not automatically replaced.",
                d.id
            ));
        }
        List<String> names = new ArrayList<>();
        List<Integer> ids = new ArrayList<>();
        names.add(I18n.t("Sin efecto", "No effect"));
        ids.add(0);
        int current = 0;
        for (Catalog.Effect e : engine.catalog.effects) {
            if (e.experimental() && !engine.experimental) continue;
            if (e.id == d.id) current = names.size();
            names.add(e.label() + (e.experimental() ? I18n.t(" · experimental", " · experimental") : ""));
            ids.add(e.id);
        }
        Spinner effects = spinner(body, I18n.f("Efecto de DSP %d", "DSP %d effect", slot + 1), names, current);
        button(body, I18n.t("Aplicar efecto seleccionado", "Apply selected effect"), () -> {
            int id = ids.get(effects.getSelectedItemPosition());
            run(I18n.f("Cambiar efecto DSP %d", "Change DSP %d effect", slot + 1), () -> engine.effect(slot, id));
        });
        button(body, I18n.f("Consultar parámetros de DSP %d", "Read DSP %d parameters", slot + 1), () ->
            run(I18n.t("Consultar DSP", "Read DSP"), () -> {
                app.session.query(3, 3, 0, slot, 85, 1);
                app.session.query(3, 3, 0, slot, 86, 1);
                app.session.query(3, 3, 0, slot, 87, 14);
            }));
        if (selected == null) return;
        text(body, selected.help());
        CheckBox bypass = check(body, I18n.f("Omitir efecto DSP %d (bypass)", "Bypass DSP %d effect", slot + 1), d.bypass);
        button(body, I18n.f("Enviar bypass de DSP %d", "Send DSP %d bypass", slot + 1), () -> {
            boolean value = bypass.isChecked();
            run(I18n.t("Cambiar bypass", "Change bypass"), () -> engine.bypass(slot, value));
        });
        final boolean[] previous = {d.bypass};
        bindings.add(() -> {
            if (previous[0] != engine.state.dsp[slot].bypass) {
                previous[0] = engine.state.dsp[slot].bypass;
                bypass.setChecked(previous[0]);
            }
        });
        for (Catalog.Param p : selected.parameters) {
            param(p,
                () -> engine.state.dsp[slot].values.getOrDefault(p.name, p.min(engine.state.model)),
                () -> engine.state.dsp[slot].parametersKnown,
                value -> run(I18n.t("Enviar ", "Send ") + p.label(), () -> engine.dspParameter(slot, p, value)),
                !selected.experimental() || engine.experimental);
        }
        button(body, I18n.f("Aleatorizar parámetros de DSP %d", "Randomize DSP %d parameters", slot + 1), () ->
            confirm(I18n.t("Aleatorizar DSP", "Randomize DSP"),
                I18n.t("Se cambiarán los parámetros del efecto actual. Puede ser necesario ajustar el volumen.", "Current effect parameters will change. You may need to adjust volume."),
                () -> run(I18n.t("Aleatorizar DSP", "Randomize DSP"), () -> engine.randomDsp(slot))));
    }

    private String instrumentLabel(int id) {
        try {
            for (Catalog.Instrument inst : engine.catalog.instruments(engine.state.model)) {
                if (inst.id == id) return inst.toString();
            }
        } catch (JSONException ignored) {}
        return I18n.t("Tono ", "Tone ") + id;
    }

    private void mixer() {
        String[] layers = {
            I18n.t("Superior 1", "Upper 1"),
            I18n.t("Superior 2", "Upper 2"),
            I18n.t("Inferior 1", "Lower 1"),
            I18n.t("Inferior 2", "Lower 2")
        };
        for (int i = 0; i < 4; i++) {
            final int layer = i;
            heading(layers[i]);
            TextView info = text(body, "");
            bindings.add(() -> {
                int id = engine.state.tones[layer];
                boolean known = engine.state.toneKnown[layer];
                String label = (!known && id <= 0)
                    ? I18n.t("Tono: sin lectura actual", "Tone: no current reading")
                    : getString(R.string.tone_status, instrumentLabel(id), known ? I18n.t("leído", "read") : I18n.t("sin lectura actual", "no current reading"));
                info.setText(label);
            });
            instrumentPicker(layer, false);
            try {
                Catalog.Param volume = synthetic("Volume", I18n.t("Volumen ", "Volume ") + layers[i], 0, 127);
                Catalog.Param pan = synthetic("Pan", I18n.t("Panorámica ", "Pan ") + layers[i], -64, 63);
                param(volume, () -> engine.state.volumes[layer], () -> engine.state.volumeKnown[layer],
                    v -> run(I18n.f("Volumen capa %d", "Layer %d volume", layer + 1), () -> engine.mixer(layer, false, v)), true);
                param(pan, () -> engine.state.pans[layer], () -> engine.state.panKnown[layer],
                    v -> run(I18n.f("Panorámica capa %d", "Layer %d pan", layer + 1), () -> engine.mixer(layer, true, v)), true);
            } catch (JSONException e) {
                throw new IllegalStateException(e);
            }
        }
    }

    private Catalog.Param synthetic(String canonicalName, String localizedLabel, int min, int max) throws JSONException {
        String helpEs = "Use la barra, los botones o el campo numérico. El cambio se aplica al pulsar Enviar.";
        String helpEn = "Use the slider, buttons, or numeric field. Changes apply when you tap Send.";
        return new Catalog.Param(new JSONObject()
            .put("id", 0)
            .put("name", canonicalName)
            .put("display_name_es", localizedLabel)
            .put("display_name_en", localizedLabel)
            .put("description_es", helpEs)
            .put("description_en", helpEn)
            .put("type", "KNOB")
            .put("choices", new JSONArray().put(min).put(max)));
    }

    private void files() {
        text(body, I18n.t(
            "JSON conserva los nombres y valores del formato de escritorio. Abrir un archivo sólo prepara una vista local: después podrá elegir el tono base y aplicarlo.",
            "JSON preserves desktop format names and values. Opening a file only stages a local preview: you can then choose the parent tone and apply it."
        ));
        button(body, I18n.t("Abrir tono JSON", "Open JSON tone"), () -> open(0, "*/*"));
        TextView preview = text(body, "");
        bindings.add(() -> preview.setText(app.imported == null
            ? I18n.t("Ningún JSON preparado", "No JSON staged")
            : I18n.f("JSON preparado: %s · %s · base: %s", "Staged JSON: %s · %s · parent: %s",
                app.imported.name, app.imported.model, app.imported.parent == null ? I18n.t("no encontrada", "not found") : app.imported.parent)));
        CheckBox useCurrent = check(body, I18n.t("Aplicar sobre el tono base actual", "Apply onto current parent tone"), false);
        button(body, I18n.t("Aplicar JSON preparado al teclado", "Apply staged JSON to keyboard"), () -> {
            ToneState prepared = app.imported;
            boolean current = useCurrent.isChecked();
            if (prepared == null) throw new IllegalStateException(I18n.t("Abra primero un JSON", "Open a JSON file first"));
            confirm(I18n.t("Aplicar tono JSON", "Apply JSON tone"),
                I18n.t("Se escribirán parámetros y efectos en el tono de edición del teclado. Los controles experimentales se omiten mientras su edición esté deshabilitada.", "Parameters and effects will be written to the keyboard's edit buffer. Experimental controls are skipped while disabled."),
                () -> run(I18n.t("Aplicar JSON", "Apply JSON"), () -> engine.applyJson(prepared, current)));
        });
        addUndoButton();
        button(body, I18n.t("Preparar exportación JSON", "Prepare JSON export"), () ->
            run(I18n.t("Preparar JSON", "Prepare JSON"), () -> {
                synchronized (engine) {
                    app.publish(engine.state.json().toString(2).getBytes(StandardCharsets.UTF_8), "tono.json", "application/json");
                }
            }));
        button(body, I18n.t("Ver JSON del tono actual", "View current tone JSON"), () -> {
            try { showText(I18n.t("JSON del tono", "Tone JSON"), engine.state.json().toString(2)); }
            catch (JSONException e) { throw new IllegalStateException(e); }
        });

        heading(I18n.t("Biblioteca local de tonos", "Local tone library"));
        TextView libSummary = text(body, "");
        bindings.add(() -> libSummary.setText(I18n.f("Tonos guardados en el teléfono: %d", "Tones saved on phone: %d", app.library.list().size())));
        button(body, I18n.t("Guardar tono actual en biblioteca", "Save current tone to library"), this::promptSaveLibrary);
        button(body, I18n.t("Cargar tono de la biblioteca", "Load tone from library"), () -> pickLibraryTone(false));
        button(body, I18n.t("Borrar tono de la biblioteca", "Delete tone from library"), () -> pickLibraryTone(true));

        heading(I18n.t("Archivos TON", "TON files"));
        text(body, I18n.t(
            "TON se construye con lecturas actuales de todos los campos necesarios. En CT-X700/800 su exportación sigue siendo experimental. Si una consulta necesaria falla, no se genera un tono con datos inventados.",
            "TON files are built from live readings of every required address. On CT-X700/800, TON export remains experimental. If any required query fails, no fabricated data is written."
        ));
        button(body, I18n.t("Leer teclado y preparar archivo TON", "Read keyboard and prepare TON file"), () -> {
            if (engine.state.model.equals("CT-X700/800") && !engine.experimental) {
                throw new IllegalStateException(I18n.t("Habilite edición experimental antes de exportar TON para CT-X700/800", "Enable experimental editing before exporting TON for CT-X700/800"));
            }
            promptName(I18n.t("Nombre TON (hasta 8 caracteres ASCII)", "TON name (up to 8 ASCII characters)"),
                name -> run(I18n.t("Leer tono completo", "Read full tone"), () -> app.publish(Protocol.wrap(app.session.readCurrent(name, engine.progress)), "tono.ton", "application/octet-stream")));
        });
        button(body, I18n.t("Validar un archivo TON", "Validate a TON file"), () -> open(3, "*/*"));
        outputControls();
    }

    private void promptSaveLibrary() {
        idle();
        EditText e = new EditText(this);
        e.setSingleLine(true);
        e.setContentDescription(I18n.t("Nombre en biblioteca local", "Local library tone name"));
        String defaultName = engine.state.name != null && !engine.state.name.trim().isEmpty()
            ? engine.state.name.trim()
            : (engine.state.parent != null ? engine.state.parent.name : "Tono");
        e.setText(defaultName.length() <= 64 ? defaultName : defaultName.substring(0, 64));
        AlertDialog dialog = new AlertDialog.Builder(this)
            .setTitle(I18n.t("Guardar en biblioteca", "Save to library"))
            .setView(e)
            .setPositiveButton(I18n.t("Guardar", "Save"), null)
            .setNegativeButton(I18n.t("Cancelar", "Cancel"), null)
            .create();
        dialog.setOnShowListener(d -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            try {
                String name = ToneLibrary.validateName(e.getText().toString());
                String json;
                synchronized (engine) { json = engine.state.json().toString(2); }
                app.library.save(name, json);
                app.status = I18n.f("Tono guardado en biblioteca: %s", "Tone saved to library: %s", name);
                dialog.dismiss();
                refresh();
            } catch (Exception ex) {
                e.setError(ex.getMessage());
            }
        }));
        dialog.show();
    }

    private void pickLibraryTone(boolean deleteMode) {
        idle();
        List<String> names = app.library.list();
        if (names.isEmpty()) {
            app.status = I18n.t("La biblioteca local está vacía", "Local library is empty");
            refresh();
            return;
        }
        String[] items = names.toArray(new String[0]);
        new AlertDialog.Builder(this)
            .setTitle(deleteMode ? I18n.t("Borrar tono de biblioteca", "Delete library tone") : I18n.t("Cargar tono de biblioteca", "Load library tone"))
            .setItems(items, (d, index) -> {
                String selected = items[index];
                if (deleteMode) {
                    confirm(I18n.t("Borrar de biblioteca", "Delete from library"),
                        I18n.f("Se eliminará «%s» de la biblioteca local.", "Deletes '%s' from the local library.", selected),
                        () -> {
                            app.library.delete(selected);
                            app.status = I18n.f("Tono eliminado de biblioteca: %s", "Tone deleted from library: %s", selected);
                            refresh();
                        });
                } else {
                    guard(() -> {
                        try {
                            String raw = app.library.load(selected);
                            app.imported = ToneState.fromJson(engine.catalog, new JSONObject(raw), engine.state.model);
                            app.status = I18n.f("Tono cargado de biblioteca como JSON preparado: %s", "Tone loaded from library as staged JSON: %s", selected);
                            refresh();
                        } catch (Exception ex) {
                            throw new IllegalStateException(ex.getMessage(), ex);
                        }
                    });
                }
            })
            .setNegativeButton(I18n.t("Cancelar", "Cancel"), null)
            .show();
    }

    private void outputControls() {
        outputNotice = text(body, "");
        bindings.add(() -> outputNotice.setText(app.output == null
            ? I18n.t("Sin archivo preparado", "No file prepared")
            : I18n.f("Archivo preparado: %s · %d bytes", "Prepared file: %s · %d bytes", app.outputName, app.output.length)));
        button(body, I18n.t("Guardar archivo preparado…", "Save prepared file…"), () -> {
            if (app.output == null) throw new IllegalStateException(I18n.t("Prepare primero un archivo", "Prepare a file first"));
            Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType(app.outputMime)
                .putExtra(Intent.EXTRA_TITLE, app.outputName);
            startActivityForResult(intent, SAVE);
        });
    }

    private void memory() {
        text(body, I18n.t(
            "Tonos de usuario 801–900. Las escrituras reemplazan el contenido de la posición seleccionada. CT-X700/800 no tiene esta memoria.",
            "User tones 801–900. Writes replace the selected slot's contents. CT-X700/800 does not have user memory."
        ));
        if (!engine.catalog.hasMemory(engine.state.model)) {
            text(body, I18n.t(
                "Memoria de usuario no disponible para el modelo seleccionado. Use JSON para guardar y recuperar sus ajustes.",
                "User memory is unavailable for the selected model. Use JSON to save and restore your settings."
            ));
            return;
        }
        EditText number = edit(body, I18n.t("Número de tono de usuario, 801 a 900", "User tone number, 801 to 900"), "801", true);
        Supplier<Integer> tone = () -> {
            int n = num(number);
            if (n < 801 || n > 900) throw new IllegalArgumentException(I18n.t("Use un tono de 801 a 900", "Use a tone from 801 to 900"));
            return n;
        };
        button(body, I18n.t("Consultar los 100 nombres de memoria", "Read all 100 memory names"), () -> run(I18n.t("Leer nombres de memoria", "Read memory names"), () -> engine.names()));
        button(body, I18n.t("Mostrar nombres consultados", "Show read names"), () -> {
            StringBuilder s = new StringBuilder();
            for (int n = 801; n <= 900; n++) s.append(n).append(": ").append(engine.userNames.getOrDefault(n, I18n.t("sin consultar", "not queried"))).append('\n');
            showText(I18n.t("Memoria de usuario", "User memory"), s.toString());
        });
        button(body, I18n.t("Seleccionar tono de memoria", "Select memory tone"), () -> {
            int n = tone.get();
            run(I18n.t("Seleccionar tono ", "Select tone ") + n, () -> engine.select(0, n, false));
        });
        button(body, I18n.t("Exportar posición de memoria a TON", "Export memory slot to TON"), () -> {
            int n = tone.get();
            run(I18n.t("Descargar tono ", "Download tone ") + n, () -> app.publish(Protocol.wrap(engine.download(n)), "tono-" + n + ".ton", "application/octet-stream"));
        });
        button(body, I18n.t("Importar TON a posición de memoria", "Import TON to memory slot"), () -> { fileTone = tone.get(); open(1, "*/*"); });
        TextView prepared = text(body, "");
        bindings.add(() -> prepared.setText(app.memoryImport == null
            ? I18n.t("Ninguna importación de memoria preparada", "No memory import staged")
            : I18n.f("Importación validada para %s: %s", "Validated import for %s: %s", app.memoryImportModel, app.memoryImport.keySet())));
        button(body, I18n.t("Aplicar importación de memoria preparada", "Apply staged memory import"), () -> {
            Map<Integer, byte[]> entries = app.memoryImport;
            if (entries == null) throw new IllegalStateException(I18n.t("Abra primero un TON o una copia ZIP", "Open a TON or ZIP backup first"));
            if (!engine.state.model.equals(app.memoryImportModel)) {
                throw new IllegalStateException(I18n.f("Vuelva al modelo para el que preparó la importación: %s", "Switch back to the model this import targets: %s", app.memoryImportModel));
            }
            confirm(I18n.t("Reemplazar tonos de memoria", "Replace memory tones"),
                I18n.t("Se sobrescribirán estas posiciones con los archivos validados: ", "These slots will be overwritten with the validated files: ") + entries.keySet(),
                () -> run(I18n.t("Importar tonos a memoria", "Import tones to memory"), () -> {
                    for (Map.Entry<Integer, byte[]> entry : entries.entrySet()) {
                        engine.progress.accept(I18n.t("Importando ", "Importing ") + entry.getKey());
                        engine.upload(entry.getKey(), entry.getValue());
                    }
                    app.memoryImport = null;
                }));
        });
        button(body, I18n.t("Guardar tono actual en esta posición", "Save current tone to this slot"), () -> {
            int n = tone.get();
            promptName(I18n.t("Nombre para memoria", "Memory tone name"),
                name -> confirm(I18n.t("Reemplazar tono ", "Replace tone ") + n,
                    I18n.f("Se leerá el tono actual y se sobrescribirá la posición %d.", "Reads the current tone and overwrites slot %d.", n),
                    () -> run(I18n.t("Guardar tono en memoria", "Save tone to memory"), () -> engine.currentToMemory(n, name))));
        });
        button(body, I18n.t("Renombrar posición de memoria", "Rename memory slot"), () -> {
            int n = tone.get();
            promptName(I18n.t("Nuevo nombre", "New name"),
                name -> confirm(I18n.t("Renombrar tono ", "Rename tone ") + n,
                    I18n.t("Se descargará el tono, cambiará su nombre y se volverá a escribir en la misma posición.", "Downloads the tone, renames it, and writes it back to the same slot."),
                    () -> run(I18n.t("Renombrar tono", "Rename tone"), () -> engine.rename(n, name))));
        });
        button(body, I18n.t("Borrar posición de memoria", "Delete memory slot"), () -> {
            int n = tone.get();
            confirm(I18n.t("Borrar tono ", "Delete tone ") + n,
                I18n.f("Se reemplazará el tono de la posición %d por el tono vacío original. Esta operación no tiene deshacer.", "Replaces slot %d with the original empty tone. This cannot be undone.", n),
                () -> run(I18n.t("Borrar tono ", "Delete tone ") + n, () -> engine.upload(n, ToneApp.read(getAssets().open("empty-tone.bin"), 456))));
        });
        EditText destination = edit(body, I18n.t("Posición de destino para copiar o intercambiar (801 a 900)", "Destination slot for copy or swap (801 to 900)"), "802", true);
        button(body, I18n.t("Copiar posición a destino", "Copy slot to destination"), () -> {
            int from = tone.get(), to = num(destination);
            if (to < 801 || to > 900) throw new IllegalArgumentException(I18n.t("Destino de 801 a 900", "Destination 801 to 900"));
            confirm(I18n.f("Copiar tono %d a %d", "Copy tone %d to %d", from, to),
                I18n.t("Se sobrescribirá la posición de destino. El tono de origen se conserva.", "Destination slot will be overwritten. Source tone is kept."),
                () -> run(I18n.t("Copiar tono de memoria", "Copy memory tone"), () -> engine.copyMemory(from, to)));
        });
        button(body, I18n.t("Intercambiar dos posiciones", "Swap two slots"), () -> {
            int from = tone.get(), to = num(destination);
            if (to < 801 || to > 900) throw new IllegalArgumentException(I18n.t("Destino de 801 a 900", "Destination 801 to 900"));
            confirm(I18n.f("Intercambiar %d y %d", "Swap %d and %d", from, to),
                I18n.t("Se escribirán ambas posiciones. Prepare una copia ZIP antes de reorganizar; una desconexión puede interrumpir la segunda escritura.", "Both slots will be written. Make a ZIP backup first; disconnection could interrupt the second write."),
                () -> run(I18n.t("Intercambiar tonos", "Swap tones"), () -> engine.swapMemory(from, to)));
        });
        button(body, I18n.t("Mover tono y desplazar posiciones intermedias", "Move tone and shift intermediate slots"), () -> {
            int from = tone.get(), to = num(destination);
            if (to < 801 || to > 900) throw new IllegalArgumentException(I18n.t("Destino de 801 a 900", "Destination 801 to 900"));
            confirm(I18n.f("Mover tono %d a %d", "Move tone %d to %d", from, to),
                I18n.t("Las posiciones intermedias se desplazarán para conservar su orden. Se leerán todas antes de escribir. Prepare una copia ZIP: una interrupción puede dejar el movimiento parcial.", "Intermediate slots will shift to keep order. All affected slots are read first. Make a ZIP backup first."),
                () -> run(I18n.t("Mover tono de memoria", "Move memory tone"), () -> engine.moveMemory(from, to)));
        });
        batchMemory();
        outputControls();
    }

    private void batchMemory() {
        EditText list = edit(body, I18n.t("Posiciones para operaciones múltiples (ejemplo: 801,802,805)", "Slots for batch operations (example: 801,802,805)"), "", false);
        Supplier<int[]> selected = () -> {
            String raw = list.getText().toString().trim();
            if (raw.isEmpty()) throw new IllegalArgumentException(I18n.t("Indique al menos una posición (ejemplo: 801,802,805)", "Specify at least one slot (example: 801,802,805)"));
            String[] a = raw.split(",");
            if (a.length > 100) throw new IllegalArgumentException(I18n.t("Máximo 100 posiciones", "Maximum 100 slots"));
            Set<Integer> set = new LinkedHashSet<>();
            for (String s : a) {
                String trimmed = s.trim();
                if (trimmed.isEmpty()) continue;
                int n;
                try { n = Integer.parseInt(trimmed); }
                catch (NumberFormatException ex) { throw new IllegalArgumentException(I18n.t("Posición no válida: ", "Invalid slot: ") + trimmed); }
                if (n < 801 || n > 900) throw new IllegalArgumentException(I18n.t("Use posiciones de 801 a 900", "Use slots 801 to 900"));
                set.add(n);
            }
            if (set.isEmpty()) throw new IllegalArgumentException(I18n.t("Indique al menos una posición de 801 a 900", "Specify at least one slot from 801 to 900"));
            int[] result = new int[set.size()];
            int j = 0;
            for (int n : set) result[j++] = n;
            return result;
        };
        button(body, I18n.t("Preparar copia ZIP de posiciones seleccionadas", "Prepare ZIP backup of selected slots"), () -> {
            int[] numbers = selected.get();
            run(I18n.t("Respaldar memoria", "Backup memory"), () -> {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                try (java.util.zip.ZipOutputStream zip = new java.util.zip.ZipOutputStream(bytes)) {
                    for (int n : numbers) {
                        engine.progress.accept(I18n.t("Respaldando tono ", "Backing up tone ") + n);
                        byte[] tone = Protocol.wrap(engine.download(n));
                        zip.putNextEntry(new java.util.zip.ZipEntry("tono-" + n + ".ton"));
                        zip.write(tone);
                        zip.closeEntry();
                    }
                }
                app.publish(bytes.toByteArray(), "tonos.zip", "application/zip");
            });
        });
        button(body, I18n.t("Restaurar posiciones desde una copia ZIP", "Restore slots from a ZIP backup"), () -> open(4, "*/*"));
        button(body, I18n.t("Borrar posiciones seleccionadas", "Delete selected slots"), () -> {
            int[] numbers = selected.get();
            confirm(I18n.t("Borrar varios tonos", "Delete multiple tones"),
                I18n.f("Se sobrescribirán estas posiciones: %s. No hay deshacer.", "These slots will be overwritten: %s. Cannot be undone.", Arrays.toString(numbers)),
                () -> run(I18n.t("Borrar tonos seleccionados", "Delete selected tones"), () -> {
                    byte[] empty = ToneApp.read(getAssets().open("empty-tone.bin"), 456);
                    for (int n : numbers) {
                        engine.progress.accept(I18n.t("Borrando ", "Deleting ") + n);
                        engine.upload(n, empty);
                    }
                }));
        });
    }

    private void experimental() {
        text(body, I18n.t(
            "Una respuesta no confirma la función, el rango ni el efecto audible. Las capturas iniciales son del 19/10/2026; no equivalen a una consulta actual.",
            "A read response does not confirm a parameter's function, range, or audible effect. Initial captures are from 2026-10-19 and are not current readings."
        ));
        CheckBox enabled = check(body, I18n.t("Habilitar edición de controles en investigación y tonos de calibración", "Enable editing of controls under investigation and calibration tones"), engine.experimental);
        enabled.setOnCheckedChangeListener((b, value) -> {
            if (app.busy.get()) {
                enabled.setChecked(engine.experimental);
                return;
            }
            engine.experimental = value;
            render();
        });
        EditText parameter = edit(body, I18n.t("Parámetro para lectura (0 a 122, 200, 201 o 202)", "Parameter to read (0 to 122, 200, 201, or 202)"), "44", true);
        EditText block = edit(body, I18n.t("Bloque para lectura (0 a 6)", "Block to read (0 to 6)"), "0", true);
        button(body, I18n.t("Consultar parámetro seleccionado", "Read selected parameter"), () -> {
            int p = num(parameter), b = num(block);
            if (!((p >= 0 && p <= 122) || p == 200 || p == 201 || p == 202) || b < 0 || b > 6) {
                throw new IllegalArgumentException(I18n.t("Dirección fuera de la lista de investigación", "Address outside the research list"));
            }
            run(I18n.t("Consultar parámetro ", "Read parameter ") + p, () -> {
                byte[] data = app.session.query(3, 3, 0, b, p, p == 0 || p == 84 ? 16 : p == 87 ? 14 : 1);
                app.status = I18n.f("Parámetro %d, bloque %d: %s", "Parameter %d, block %d: %s", p, b, Protocol.hex(data));
            });
        });
        button(body, I18n.t("Ver lecturas y sus orígenes", "View readings and sources"), () -> {
            StringBuilder s = new StringBuilder();
            synchronized (engine) {
                for (JSONObject o : engine.state.observations.values()) {
                    s.append(I18n.t("Parámetro ", "Parameter ")).append(o.optInt("parameter"))
                        .append(I18n.t(", bloque ", ", block ")).append(o.optInt("block"))
                        .append(": ").append(o.opt("data")).append(" · ").append(o.optString("origin")).append('\n');
                }
            }
            showText(I18n.t("Lecturas e instantáneas", "Readings and snapshots"), s.toString());
        });
        button(body, I18n.t("Preparar instantánea experimental", "Prepare experimental snapshot"), () ->
            run(I18n.t("Crear instantánea", "Create snapshot"), () -> app.publish(engine.snapshot().toString(2).getBytes(StandardCharsets.UTF_8), "instantanea.json", "application/json")));
        button(body, I18n.t("Comparar con instantánea guardada", "Compare with saved snapshot"), () -> open(2, "*/*"));
        button(body, I18n.t("Mostrar última comparación", "Show last comparison"), () ->
            showText(I18n.t("Comparación", "Comparison"), app.comparison.isEmpty() ? I18n.t("Sin comparación preparada", "No comparison prepared") : app.comparison));
        outputControls();
        for (Catalog.Param p : engine.catalog.advanced) {
            if (p.experimental()) {
                param(p, () -> engine.state.value(p), () -> engine.state.known.contains(p.key()),
                    v -> run(I18n.t("Enviar parámetro experimental", "Send experimental parameter"), () -> engine.parameter(p, v, true)), engine.experimental);
            }
        }
        text(body, I18n.t(
            "Los tres efectos DSP heredados ocultos aparecen en las listas DSP sólo cuando se habilita esta edición. Las direcciones sin identificar son exclusivamente de lectura.",
            "The three hidden inherited DSP effects appear in DSP lists only when experimental editing is enabled. Unidentified addresses are strictly read-only."
        ));
        instrumentPicker(0, true);
        heading(I18n.t("Preguntas pendientes", "Open questions"));
        text(body, I18n.t(
            "Falta confirmar el significado de datos de cinco bytes, las escalas de ataque y liberación, las ranuras DSP simultáneas, tablas de ondas y las direcciones 200–202. No se atribuyen funciones nuevas por una respuesta de lectura.",
            "Open items: meaning of 5-byte values, attack/release scaling, simultaneous DSP slots, wavetables, and addresses 200–202. A read reply alone does not confirm an audible function."
        ));
    }

    private void midi() {
        EditText p = edit(body, I18n.t("Número de parámetro MIDI (0 a 16383)", "MIDI parameter number (0 to 16383)"), "44", true);
        EditText b = edit(body, I18n.t("Bloque MIDI (0 a 16383)", "MIDI block (0 to 16383)"), "0", true);
        EditText c = edit(body, I18n.t("Categoría MIDI (0 a 127)", "MIDI category (0 to 127)"), "3", true);
        EditText m = edit(body, I18n.t("Memoria MIDI (0 a 127)", "MIDI memory (0 to 127)"), "3", true);
        EditText s = edit(body, I18n.t("Conjunto MIDI (0 a 16383)", "MIDI parameter set (0 to 16383)"), "0", true);
        EditText length = edit(body, I18n.t("Longitud solicitada (1 a 16384)", "Requested length (1 to 16384)"), "1", true);
        button(body, I18n.t("Consultar dirección MIDI", "Query MIDI address"), () -> {
            int pv = num(p), bv = num(b), cv = num(c), mv = num(m), sv = num(s), lv = num(length);
            run(I18n.t("Consulta MIDI", "MIDI query"), () -> {
                byte[] data = app.session.query(cv, mv, sv, bv, pv, lv);
                app.status = I18n.t("Respuesta MIDI: ", "MIDI reply: ") + Protocol.hex(data);
            });
        });
        EditText custom = edit(body, I18n.t("Mensaje MIDI hexadecimal personalizado", "Custom hexadecimal MIDI message"), "", false);
        text(body, I18n.t(
            "Un mensaje personalizado puede modificar el instrumento. Se muestra completo antes de enviarlo. No se envían bytes automáticamente al abrir esta pantalla.",
            "A custom message can modify the instrument. It is shown in full before sending. No bytes are sent automatically when opening this screen."
        ));
        button(body, I18n.t("Revisar y enviar mensaje MIDI", "Review and send MIDI message"), () -> {
            byte[] bytes = Protocol.parseHex(custom.getText().toString());
            confirm(I18n.t("Enviar MIDI personalizado", "Send custom MIDI"), Protocol.hex(bytes),
                () -> run(I18n.t("Enviar MIDI personalizado", "Send custom MIDI"), () -> app.session.send(bytes)));
        });
        button(body, I18n.t("Ver registro MIDI", "View MIDI log"), () -> showText(I18n.t("Registro MIDI", "MIDI log"), app.logs()));
        button(body, I18n.t("Preparar registro para guardar", "Prepare log for saving"), () ->
            app.publish(app.logs().getBytes(StandardCharsets.UTF_8), "registro-midi.txt", "text/plain"));
        button(body, I18n.t("Vaciar registro", "Clear log"), () -> {
            app.clearLog();
            app.status = I18n.t("Registro vaciado", "Log cleared");
            refresh();
        });
        outputControls();
    }

    private int parseVal(EditText e, int fallback) {
        try {
            String s = e.getText().toString().trim();
            return s.isEmpty() || s.equals("-") ? fallback : Integer.parseInt(s);
        } catch (NumberFormatException ex) {
            return fallback;
        }
    }

    private int num(EditText e) {
        String s = e.getText().toString().trim();
        if (s.isEmpty()) throw new IllegalArgumentException(I18n.t("Rellene el campo numérico antes de continuar", "Fill in the numeric field before continuing"));
        try { return Integer.parseInt(s); }
        catch (NumberFormatException ex) { throw new IllegalArgumentException(I18n.t("Número no válido: ", "Invalid number: ") + s); }
    }

    private void help() {
        text(body, I18n.t(
            "Android 7.0 o posterior. APK Java universal para Android de 32 y 64 bits. No requiere Python ni Android Studio en el teléfono.\n\nAccesibilidad: controles Android nativos, etiquetas en español e inglés, barras deslizantes con acciones estándar, campos numéricos, botones de incremento/decremento, casillas y listas. TalkBack puede recorrer cada elemento. También se puede navegar con Tab, Mayús+Tab, flechas y Enter en un teclado físico.\n\nPor defecto mover una barra no transmite MIDI; el botón Enviar aplica el valor (puede activar Envío inmediato en Conexión). Sincronizar obtiene lecturas del teclado y no cambia parámetros. Los estados sin lectura actual deben verificarse.\n\nLos archivos se abren y guardan con el selector de documentos de Android, sin permisos de almacenamiento general. La biblioteca local guarda tonos JSON privados dentro de la app. Un borrador local conserva el tono de trabajo; se considera sin lectura actual tras reiniciar.\n\nLas operaciones no bloquean la interfaz. Cancelar detiene las siguientes solicitudes; los cambios que ya se enviaron al instrumento no se deshacen (use Deshacer / Alternar A-B tras importar o aleatorizar). Tras un fallo de escritura, sincronice y compruebe el instrumento.\n\nLas capturas y pruebas de software no certifican funcionamiento físico del MIDI ni accesibilidad auditiva con TalkBack.",
            "Android 7.0 or later. Universal Java APK for 32- and 64-bit Android. Requires no Python or Android Studio on the phone.\n\nAccessibility: native Android controls, English and Spanish labels, standard slider actions, numeric inputs, step buttons, checkboxes, and lists. TalkBack and physical keyboard navigation (Tab, Shift+Tab, arrows, Enter) are supported.\n\nBy default, moving a slider sends no MIDI; tap Send to apply (optional Live send is available under Connection). Sync reads values from the keyboard without writing parameters.\n\nFiles open and save via Android's document picker without broad storage permissions. The local library stores private JSON tones inside the app. A local draft preserves work across restarts.\n\nOperations keep the UI responsive. Cancel stops pending queries; already sent writes are not automatically reverted (use Undo / A-B toggle after import or randomization). Software tests do not certify physical USB-MIDI or spoken TalkBack behavior."
        ));
        text(body, connectionHelp());
        button(body, I18n.t("Avisos y licencias", "Notices & licenses"), () -> {
            try { showText(I18n.t("Avisos", "Notices"), app.asset("NOTICE.txt") + "\n\n" + app.asset("LICENSE-desktop.md")); }
            catch (IOException e) { throw new IllegalStateException(e); }
        });
        button(body, I18n.t("Texto GPL conservado", "Preserved GPL text"), () -> {
            try { showText("GPL", app.asset("licenses/GPL-3.0.txt")); }
            catch (IOException e) { throw new IllegalStateException(e); }
        });
    }

    private void promptName(String title, Consumer<String> callback) {
        EditText e = new EditText(this);
        e.setSingleLine(true);
        e.setMinHeight(dp(48));
        e.setHint(title);
        e.setContentDescription(title);
        e.setText(engine.state.name.length() <= 8 ? engine.state.name : engine.state.name.substring(0, 8));
        AlertDialog dialog = new AlertDialog.Builder(this)
            .setTitle(title)
            .setView(e)
            .setPositiveButton(I18n.t("Aceptar", "OK"), null)
            .setNegativeButton(I18n.t("Cancelar", "Cancel"), null)
            .create();
        dialog.setOnShowListener(d -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String name = e.getText().toString();
            if (name.isEmpty() || name.length() > 8 || !name.matches("[\\x20-\\x7E]+")) {
                e.setError(I18n.t("Use de 1 a 8 caracteres ASCII imprimibles", "Use 1 to 8 printable ASCII characters"));
                return;
            }
            dialog.dismiss();
            guard(() -> callback.accept(name));
        }));
        dialog.show();
    }

    private void showText(String title, String content) {
        TextView text = new TextView(this);
        text.setText(content);
        text.setTextSize(16);
        text.setTextIsSelectable(true);
        text.setPadding(dp(16), dp(12), dp(16), dp(12));
        ScrollView scroll = new ScrollView(this);
        scroll.addView(text);
        new AlertDialog.Builder(this).setTitle(title).setView(scroll).setPositiveButton(I18n.t("Cerrar", "Close"), null).show();
    }

    private void open(int mode, String mime) {
        idle();
        loadMode = mode;
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT)
            .addCategory(Intent.CATEGORY_OPENABLE)
            .setType(mime);
        startActivityForResult(intent, OPEN);
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (result != RESULT_OK || data == null || data.getData() == null) return;
        Uri uri = data.getData();
        if (request == SAVE) {
            byte[] output = app.output;
            if (output == null) {
                error(I18n.t("El archivo preparado ya no está disponible", "The prepared file is no longer available"));
                return;
            }
            run(I18n.t("Guardar archivo", "Save file"), () -> {
                DocumentFiles.write(getContentResolver(), uri, output);
                app.status = I18n.t("Archivo guardado correctamente", "File saved successfully");
            });
        }
        if (request == OPEN) {
            final int mode = loadMode, tone = fileTone;
            run(I18n.t("Leer archivo", "Read file"), () -> {
                byte[] bytes = ToneApp.read(getContentResolver().openInputStream(uri), 2_000_000);
                if (mode == 0) {
                    ToneState parsed = ToneState.fromJson(engine.catalog, new JSONObject(new String(bytes, StandardCharsets.UTF_8)), engine.state.model);
                    app.imported = parsed;
                    app.status = I18n.t("JSON validado y preparado. Aún no se envió al teclado.", "JSON validated and staged. Not sent to the keyboard yet.");
                } else if (mode == 2) {
                    app.comparison = engine.compare(new JSONObject(new String(bytes, StandardCharsets.UTF_8)));
                    app.status = I18n.t("Comparación preparada. Pulse Mostrar última comparación.", "Comparison ready. Tap Show last comparison.");
                } else if (mode == 4) {
                    engine.requireMemory();
                    Map<Integer, byte[]> entries = MemoryBackup.read(bytes);
                    app.memoryImport = entries;
                    app.memoryImportModel = engine.state.model;
                    app.status = I18n.t("Copia ZIP validada. En Memoria pulse Aplicar importación de memoria preparada para revisar las posiciones.", "ZIP backup validated. In Memory tap Apply staged memory import to review slots.");
                } else if (mode == 5) {
                    SmfYamaha.parse(bytes, queryDisplayName(uri, "style.sty"));
                    app.loadedStyBytes = bytes;
                    app.loadedStyName = queryDisplayName(uri, "style.sty");
                    app.status = I18n.f("Estilo cargado: %s (%d bytes).", "Loaded style: %s (%d bytes).", app.loadedStyName, bytes.length);
                } else if (mode == 6) {
                    Ac7Codec.parse(bytes);
                    app.loadedTemplateBytes = bytes;
                    app.loadedTemplateName = queryDisplayName(uri, "template.AC7");
                    app.status = I18n.f("Plantilla AC7 cargada: %s.", "Loaded template AC7: %s.", app.loadedTemplateName);
                } else if (mode == 7) {
                    app.loadedAc7 = Ac7Codec.parse(bytes);
                    app.loadedAc7Name = queryDisplayName(uri, "rhythm.AC7");
                    app.status = I18n.f("Ritmo AC7 cargado: %s.", "Loaded AC7 rhythm: %s.", app.loadedAc7Name);
                } else if (mode == 8) {
                    app.loadedRbk = RbkCodec.parse(bytes);
                    app.loadedRbkName = queryDisplayName(uri, "BANK.RBK");
                    app.status = I18n.f("Banco RBK cargado: %s.", "Loaded RBK bank: %s.", app.loadedRbkName);
                } else if (mode == 9) {
                    Ac7Codec.parse(bytes);
                    app.loadedMergeAc7Bytes = bytes;
                    app.loadedMergeAc7Name = queryDisplayName(uri, "source.AC7");
                    app.status = I18n.f("AC7 de origen listo para combinar: %s.", "Source AC7 ready to merge: %s.", app.loadedMergeAc7Name);
                } else {
                    byte[] raw = Protocol.unwrap(bytes);
                    if (mode == 3) {
                        app.status = I18n.t("Archivo TON válido: 456 bytes de tono y CRC correcto", "Valid TON file: 456 tone bytes and valid CRC");
                    } else {
                        Map<Integer, byte[]> entries = new LinkedHashMap<>();
                        entries.put(tone, raw);
                        app.memoryImport = entries;
                        app.memoryImportModel = engine.state.model;
                        app.status = I18n.f("TON validado para la posición %d. Pulse Aplicar importación de memoria preparada para continuar.", "TON validated for slot %d. Tap Apply staged memory import to continue.", tone);
                    }
                }
            });
        }
    }

    private String queryDisplayName(Uri uri, String fallback) {
        try (android.database.Cursor c = getContentResolver().query(uri, new String[]{android.provider.OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                String n = c.getString(0);
                if (n != null && !n.trim().isEmpty()) return n.trim();
            }
        } catch (Exception ignored) {}
        return fallback;
    }
}
