package org.tonemutant.android;

import android.app.AlertDialog;
import android.widget.*;
import java.io.File;
import java.util.*;

/** Accessible native Android UI builders for the 3 CT-X Studio sections (STY, AC7/USB, RBK). */
final class CtxStudioUi {
    interface Host {
        ToneApp app();
        Engine engine();
        LinearLayout body();
        TextView text(LinearLayout parent, String value);
        TextView heading(String value);
        Button button(LinearLayout parent, String name, Runnable action);
        Spinner spinner(LinearLayout parent, String label, List<?> choices, int selected);
        EditText edit(LinearLayout parent, String label, String value, boolean numeric);
        CheckBox check(LinearLayout parent, String label, boolean selected);
        void confirm(String title, String detail, Runnable action);
        void run(String label, ToneApp.Work action);
        void openDoc(int mode, String mime);
        void savePrepared();
        void showText(String title, String content);
        void refreshUi();
    }

    private CtxStudioUi() {}

    private static List<String> slotLabels() {
        List<String> out = new ArrayList<>();
        for (int i = 0; i < 10; i++) out.add((i + 1) + " (#" + (196 + i) + ")");
        return out;
    }

    private static List<String> slotLabelsWithData(ToneApp app) {
        List<String> out = new ArrayList<>();
        for (int i = 0; i < 10; i++) {
            byte[] b = app.usbRhythms.get(i);
            if (b != null) {
                try {
                    Ac7Codec.Ac7 a = Ac7Codec.parse(b);
                    out.add((i + 1) + " (#" + (196 + i) + ") — " + a.name() + " (" + b.length + " B, " + a.tempo() + " BPM)");
                } catch (Exception e) {
                    out.add((i + 1) + " (#" + (196 + i) + ") — " + b.length + " B");
                }
            } else {
                out.add((i + 1) + " (#" + (196 + i) + ") — " + I18n.t("Sin leer", "Not read"));
            }
        }
        return out;
    }

    static void renderStyConverter(Host h) {
        ToneApp app = h.app();
        LinearLayout body = h.body();
        h.text(body, I18n.t(
            "Convierte estilos Yamaha (.STY/.PRS/.BCS/.PCS) a ritmos Casio .AC7 en Java puro. "
                + "En CT-X700/800 la plantilla AC7 es opcional: si la dejas vacía se crea un AC7 limpio de 8 partes desde cero.",
            "Converts Yamaha styles (.STY/.PRS/.BCS/.PCS) to Casio .AC7 rhythms in pure Java. "
                + "On CT-X700/800 the AC7 template is optional: leaving it blank builds a clean 8-part AC7 from scratch."
        ));

        h.text(body, I18n.t("Estilo cargado: ", "Loaded style: ")
            + (app.loadedStyBytes == null ? I18n.t("Ninguno", "None") : app.loadedStyName + " (" + app.loadedStyBytes.length + " B)"));
        h.button(body, I18n.t("Abrir estilo Yamaha (.STY/.PRS)...", "Open Yamaha style (.STY/.PRS)..."),
            () -> h.openDoc(5, "*/*"));

        h.text(body, I18n.t("Plantilla AC7 (opcional): ", "Template AC7 (optional): ")
            + (app.loadedTemplateBytes == null ? I18n.t("Ninguna (crear desde cero)", "None (build from scratch)") : app.loadedTemplateName));
        h.button(body, I18n.t("Abrir plantilla AC7 opcional...", "Open optional template AC7..."),
            () -> h.openDoc(6, "*/*"));
        if (app.loadedTemplateBytes != null) {
            h.button(body, I18n.t("Quitar plantilla (crear desde cero)", "Clear template (build from scratch)"), () -> {
                app.loadedTemplateBytes = null;
                app.loadedTemplateName = "";
                h.refreshUi();
            });
        }

        List<String> models = Arrays.asList(CtxCatalog.MODEL_700_800, CtxCatalog.MODEL_3000_5000, CtxCatalog.MODEL_8000IN_9000IN);
        Spinner modelSp = h.spinner(body, I18n.t("Modelo destino", "Target model"), models, 0);

        String suggestedName = app.loadedStyName.isEmpty() ? ""
            : CtxCatalog.abbreviateRhythmName(app.loadedStyName.replaceFirst("\\.[^.]+$", ""), 8);
        EditText nameEdit = h.edit(body, I18n.t("Nombre interno del ritmo (máx. 8/12)", "Internal rhythm name (max 8/12)"), suggestedName, false);

        List<String> varLabels = Arrays.asList(
            I18n.t("Conservar / V1+V2 (2 var.)", "Keep / V1+V2 (2 var.)"),
            I18n.t("Usar V3+V4 (2 var.)", "Use V3+V4 (2 var.)"),
            I18n.t("Usar V1+V4 (2 var.)", "Use V1+V4 (2 var.)"),
            I18n.t("Dividir en 2 archivos (A+B)", "Split into 2 files (A+B)"),
            I18n.t("Conservar 4 variaciones (3000/5000)", "Keep all 4 variations (3000/5000)")
        );
        Spinner varSp = h.spinner(body, I18n.t("Modo de variaciones", "Variation mode"), varLabels, 0);

        List<String> chordLabels = Arrays.asList(
            I18n.t("CASM nativo (Maj7 → 7ª Casio, recomendado)", "CASM native (Maj7 -> Casio 7th, recommended)"),
            I18n.t("Convertir CMaj7 a Do mayor", "Convert CMaj7 to C major"),
            I18n.t("Quitar 7ª de CMaj7", "Drop 7th from CMaj7"),
            I18n.t("Sin corrección de acordes", "No chord fix")
        );
        Spinner chordSp = h.spinner(body, I18n.t("Corrección de acordes", "Chord fix"), chordLabels, 0);

        List<String> drumLabels = Arrays.asList(
            I18n.t("Yamaha XG → Casio CT-X (recomendado)", "Yamaha XG -> Casio CT-X (recommended)"),
            I18n.t("Estándar + Latino (doble kit)", "Standard + Latin (two-kit)"),
            I18n.t("Identidad (sin remapeo)", "Identity (no remapping)")
        );
        Spinner drumSp = h.spinner(body, I18n.t("Mapa de batería", "Drum map"), drumLabels, 0);

        List<String> quantLabels = Arrays.asList(
            I18n.t("Sin cuantizar (conservar groove)", "No quantization (preserve groove)"),
            I18n.t("Cuantizar batería a 1/16", "Quantize drums to 1/16"),
            I18n.t("Cuantizar batería a 1/32", "Quantize drums to 1/32")
        );
        Spinner quantSp = h.spinner(body, I18n.t("Tiempo de batería (antirebote 4 ticks activo)", "Drum timing (4-tick anti-bounce active)"), quantLabels, 0);

        EditText trEdit = h.edit(body, I18n.t("Transposición (-12 a +12)", "Transpose (-12 to +12)"), "0", true);
        CheckBox remapChk = h.check(body, I18n.t("Usar tabla comunitaria AC7Editor remap.txt", "Use AC7Editor community remap.txt"), true);
        Spinner slotSp = h.spinner(body, I18n.t("Ranura CT-X para subida directa", "CT-X slot for direct upload"), slotLabels(), 6);

        h.button(body, I18n.t("Convertir y preparar archivo AC7", "Convert & prepare AC7 file"), () -> {
            if (app.loadedStyBytes == null) throw new IllegalStateException(I18n.t("Abra primero un archivo .STY", "Open a .STY file first"));
            StyConverter.Options opt = buildOptions(app, modelSp, nameEdit, varSp, chordSp, drumSp, quantSp, trEdit, remapChk);
            byte[] styData = app.loadedStyBytes;
            String styName = app.loadedStyName;
            h.run(I18n.t("Convertir estilo Yamaha", "Convert Yamaha style"), () -> {
                StyConverter.Result res = StyConverter.convert(styData, styName, app.ctxCatalog, opt);
                app.lastStudioLog = res.logText();
                app.loadedAc7 = res.primaryAc7;
                app.loadedAc7Name = res.filenames.get(0);
                app.publish(res.outputs.get(0), res.filenames.get(0), "application/octet-stream");
                app.status = I18n.f("Convertido %s (%d bytes). Pulse Guardar archivo AC7.",
                    "Converted %s (%d bytes). Tap Save AC7 file.", res.filenames.get(0), res.outputs.get(0).length);
            });
        });

        h.button(body, I18n.t("Guardar AC7 preparado...", "Save prepared AC7..."), h::savePrepared);

        h.button(body, I18n.t("Convertir y subir directo al CT-X800", "Convert & upload directly to CT-X800"), () -> {
            if (app.loadedStyBytes == null) throw new IllegalStateException(I18n.t("Abra primero un archivo .STY", "Open a .STY file first"));
            int slot = slotSp.getSelectedItemPosition();
            StyConverter.Options opt = buildOptions(app, modelSp, nameEdit, varSp, chordSp, drumSp, quantSp, trEdit, remapChk);
            if ("split".equals(opt.variationMode)) opt.variationMode = "v1_v2";
            h.confirm(
                I18n.t("Confirmar subida de ritmo", "Confirm rhythm upload"),
                I18n.f("Se respaldará la ranura #%d, se subirá el ritmo convertido y se verificará lectura exacta.",
                    "Slot #%d will be backed up, overwritten with the converted rhythm, and verified by exact readback.", 196 + slot),
                () -> {
                    byte[] styData = app.loadedStyBytes;
                    String styName = app.loadedStyName;
                    h.run(I18n.t("Convertir y subir ritmo", "Convert & upload rhythm"), () -> {
                        StyConverter.Result res = StyConverter.convert(styData, styName, app.ctxCatalog, opt);
                        app.lastStudioLog = res.logText();
                        byte[] ac7Bytes = res.outputs.get(0);
                        File bdir = new File(app.getFilesDir(), "ctx800_rhythm_backups");
                        h.engine().uploadRhythmVerified(slot, ac7Bytes, bdir);
                        app.usbRhythms.put(slot, ac7Bytes);
                        app.status = I18n.f("Ranura #%d verificada exacta (%s, %d bytes).",
                            "Slot #%d verified exact (%s, %d bytes).", 196 + slot, res.filenames.get(0), ac7Bytes.length);
                    });
                }
            );
        });

        h.button(body, I18n.t("Ver registro de conversión", "View conversion log"), () ->
            h.showText(I18n.t("Registro STY → AC7", "STY -> AC7 log"),
                app.lastStudioLog.isEmpty() ? I18n.t("Aún no hay conversiones.", "No conversions yet.") : app.lastStudioLog));
    }

    private static StyConverter.Options buildOptions(ToneApp app, Spinner modelSp, EditText nameEdit, Spinner varSp,
            Spinner chordSp, Spinner drumSp, Spinner quantSp, EditText trEdit, CheckBox remapChk) {
        StyConverter.Options opt = new StyConverter.Options();
        opt.targetModel = (String) modelSp.getSelectedItem();
        opt.rhythmName = nameEdit.getText().toString().trim();
        opt.variationMode = StyConverter.VARIATION_MODES[varSp.getSelectedItemPosition()];
        opt.chordFix = StyConverter.CHORD_FIX_CHOICES[chordSp.getSelectedItemPosition()];
        opt.drumMapName = StyConverter.DRUM_MAP_CHOICES[drumSp.getSelectedItemPosition()];
        opt.drumQuantize = StyConverter.DRUM_QUANTIZE_CHOICES[quantSp.getSelectedItemPosition()];
        String ts = trEdit.getText().toString().trim();
        int trVal = ts.isEmpty() ? 0 : Integer.parseInt(ts);
        if (trVal < -12 || trVal > 12) throw new IllegalArgumentException(I18n.t("Transposición: -12 a +12", "Transpose: -12 to +12"));
        opt.transpose = trVal;
        opt.useCommunityRemap = remapChk.isChecked();
        opt.templateAc7 = app.loadedTemplateBytes;
        opt.drumDedupeWindow = 4;
        return opt;
    }

    static void renderAc7AndUsb(Host h) {
        ToneApp app = h.app();
        LinearLayout body = h.body();
        h.button(body, I18n.t("Abrir archivo .AC7...", "Open .AC7 file..."), () -> h.openDoc(7, "*/*"));

        if (app.loadedAc7 != null) {
            Ac7Codec.Ac7 ac7 = app.loadedAc7;
            h.text(body, Ac7Codec.describe(ac7, app.ctxCatalog, CtxCatalog.MODEL_700_800));
            EditText nameEd = h.edit(body, I18n.t("Nombre interno AC7", "Internal AC7 name"), ac7.name(), false);
            EditText tempoEd = h.edit(body, I18n.t("Tempo (BPM, 20–255)", "Tempo (BPM, 20–255)"), Integer.toString(ac7.tempo()), true);
            List<String> models = Arrays.asList(CtxCatalog.MODEL_700_800, CtxCatalog.MODEL_3000_5000, CtxCatalog.MODEL_8000IN_9000IN);
            Spinner modelSp = h.spinner(body, I18n.t("Modelo destino para remapeo", "Target model for remap"), models, 0);

            List<String> partLabels = Arrays.asList(
                I18n.t("Percusión", "Percussion"), I18n.t("Batería", "Drums"), I18n.t("Bajo", "Bass"),
                I18n.t("Acorde 1", "Chord 1"), I18n.t("Acorde 2", "Chord 2"),
                I18n.t("Acorde 3", "Chord 3"), I18n.t("Acorde 4", "Chord 4"), I18n.t("Acorde 5", "Chord 5")
            );
            Spinner partSp = h.spinner(body, I18n.t("Parte de acompañamiento", "Accompaniment part"), partLabels, 1);
            int[] row = Ac7Codec.mixerRow(ac7, Math.min(1, ac7.elements.size() - 1), 1);
            EditText volEd = h.edit(body, I18n.t("Volumen de la parte (0–127)", "Part volume (0–127)"), Integer.toString(row != null ? row[2] : 100), true);
            EditText panEd = h.edit(body, I18n.t("Paneo de la parte (0–127)", "Part pan (0–127)"), Integer.toString(row != null ? row[3] : 64), true);
            EditText revEd = h.edit(body, I18n.t("Reverb de la parte (0–127)", "Part reverb (0–127)"), Integer.toString(row != null ? row[4] : 40), true);
            EditText choEd = h.edit(body, I18n.t("Chorus de la parte (0–127)", "Part chorus (0–127)"), Integer.toString(row != null ? row[5] : 0), true);

            h.button(body, I18n.t("Aplicar cambios y mezcla al AC7", "Apply metadata & mixer to AC7"), () -> {
                String model = (String) modelSp.getSelectedItem();
                Ac7Codec.setName(ac7, nameEd.getText().toString().trim(), app.ctxCatalog.displayNameLen(model));
                Ac7Codec.setTempo(ac7, Integer.parseInt(tempoEd.getText().toString().trim()));
                String role = Ac7Codec.PART_ROLES[partSp.getSelectedItemPosition()];
                Ac7Codec.setMix(ac7, role, null,
                    Integer.parseInt(volEd.getText().toString().trim()),
                    Integer.parseInt(panEd.getText().toString().trim()),
                    Integer.parseInt(revEd.getText().toString().trim()),
                    Integer.parseInt(choEd.getText().toString().trim()));
                app.status = I18n.t("Cambios AC7 aplicados en memoria.", "AC7 edits applied in memory.");
                h.refreshUi();
            });
            h.button(body, I18n.t("Remapear tonos al modelo destino", "Remap tones to target model"), () -> {
                int ch = Ac7Codec.remapTones(ac7, app.ctxCatalog, (String) modelSp.getSelectedItem());
                app.status = I18n.f("Se remapearon %d registros de tono.", "Remapped %d tone records.", ch);
                h.refreshUi();
            });
            h.button(body, I18n.t("Preparar AC7 para guardar...", "Prepare AC7 to save..."), () -> {
                byte[] out = Ac7Codec.build(ac7);
                String fn = CtxCatalog.sanitizeFatFilename(app.loadedAc7Name.isEmpty() ? ac7.name() : app.loadedAc7Name);
                app.publish(out, fn, "application/octet-stream");
                h.savePrepared();
            });
        } else {
            h.text(body, I18n.t("Ningún archivo .AC7 cargado todavía.", "No .AC7 file loaded yet."));
        }

        h.heading(I18n.t("Ritmos de usuario en vivo (CT-X800 USB)", "Live User Rhythms (CT-X800 USB)"));
        h.button(body, I18n.t("Leer 10 ritmos del CT-X800 (#196–#205)", "Read 10 rhythms from CT-X800 (#196–#205)"), () ->
            h.run(I18n.t("Leer ritmos de usuario", "Read user rhythms"), () -> {
                Map<Integer, byte[]> got = h.engine().downloadAllRhythms();
                app.usbRhythms.clear();
                app.usbRhythms.putAll(got);
                app.status = I18n.t("10 ritmos de usuario leídos del CT-X800.", "10 user rhythms read from CT-X800.");
            }));
        Spinner slotSp = h.spinner(body, I18n.t("Ranura de ritmo (#196–#205)", "Rhythm slot (#196–#205)"), slotLabelsWithData(app), 0);

        h.button(body, I18n.t("Abrir ranura seleccionada en el editor AC7", "Open selected slot in AC7 editor"), () -> {
            int slot = slotSp.getSelectedItemPosition();
            byte[] data = app.usbRhythms.get(slot);
            if (data == null) throw new IllegalStateException(I18n.t("Primero lea los ritmos del CT-X800", "Read rhythms from CT-X800 first"));
            app.loadedAc7 = Ac7Codec.parse(data);
            app.loadedAc7Name = CtxCatalog.sanitizeFatFilename(app.loadedAc7.name());
            app.status = I18n.f("Ranura #%d cargada en el editor AC7.", "Slot #%d loaded in AC7 editor.", 196 + slot);
            h.refreshUi();
        });

        h.button(body, I18n.t("Guardar ranura seleccionada como .AC7", "Save selected slot as .AC7"), () -> {
            int slot = slotSp.getSelectedItemPosition();
            byte[] data = app.usbRhythms.get(slot);
            if (data == null) throw new IllegalStateException(I18n.t("Primero lea los ritmos del CT-X800", "Read rhythms from CT-X800 first"));
            String fn = "slot" + (slot + 1) + ".AC7";
            try { fn = CtxCatalog.sanitizeFatFilename(Ac7Codec.parse(data).name()); } catch (Exception ignored) {}
            app.publish(data, fn, "application/octet-stream");
            h.savePrepared();
        });

        h.button(body, I18n.t("Subir AC7 cargado a la ranura seleccionada", "Upload loaded AC7 to selected slot"), () -> {
            if (app.loadedAc7 == null) throw new IllegalStateException(I18n.t("Cargue o convierta primero un AC7", "Load or convert an AC7 first"));
            int slot = slotSp.getSelectedItemPosition();
            byte[] payload = Ac7Codec.build(app.loadedAc7);
            h.confirm(
                I18n.t("Confirmar escritura en CT-X800", "Confirm write to CT-X800"),
                I18n.f("Se respaldará la ranura #%d, se escribirán %d bytes y se verificará lectura exacta.",
                    "Slot #%d will be backed up, %d bytes will be written, and exact readback will be verified.", 196 + slot, payload.length),
                () -> h.run(I18n.t("Subir ritmo AC7", "Upload AC7 rhythm"), () -> {
                    File bdir = new File(app.getFilesDir(), "ctx800_rhythm_backups");
                    h.engine().uploadRhythmVerified(slot, payload, bdir);
                    app.usbRhythms.put(slot, payload);
                    app.status = I18n.f("Ranura #%d escrita y verificada exacta (%d bytes).",
                        "Slot #%d written and verified exact (%d bytes).", 196 + slot, payload.length);
                })
            );
        });
    }

    static void renderRbk(Host h) {
        ToneApp app = h.app();
        LinearLayout body = h.body();
        h.text(body, I18n.t(
            "Edita volúmenes y paneos (U1, U2, L) de bancos de registro Casio .RBK recalculando el CRC-32.",
            "Edit U1, U2, and L volumes and pans inside Casio .RBK registration banks with CRC-32 recalculation."
        ));
        h.button(body, I18n.t("Abrir banco .RBK...", "Open .RBK bank..."), () -> h.openDoc(8, "*/*"));
        if (app.loadedRbk == null) {
            h.text(body, I18n.t("Ningún archivo .RBK cargado.", "No .RBK file loaded."));
            return;
        }
        RbkCodec.RbkBank bank = app.loadedRbk;
        h.text(body, I18n.f("Archivo: %s | Teclado: %s | Ranuras: %d",
            "File: %s | Keyboard: %s | Slots: %d", app.loadedRbkName, bank.keyboard, bank.slots.size()));
        List<String> labels = new ArrayList<>();
        for (int i = 0; i < bank.slots.size(); i++) labels.add(I18n.t("Ranura ", "Slot ") + (i + 1));
        Spinner slotSp = h.spinner(body, I18n.t("Ranura de registro", "Registration slot"), labels, 0);
        RbkCodec.Slot slot = bank.slots.get(0);
        int[] p = slot.getPatches();
        int[] v = slot.getVolumes();
        int[] pan = slot.getPans();
        String model = bank.toneModel();
        h.text(body, "U1: " + patchName(app, model, p[1], p[0]) + " | U2: " + patchName(app, model, p[3], p[2]) + " | L: " + patchName(app, model, p[5], p[4]));
        EditText vu1 = h.edit(body, "U1 " + I18n.t("Volumen (0–127)", "Volume (0–127)"), Integer.toString(v[0]), true);
        EditText pu1 = h.edit(body, "U1 " + I18n.t("Paneo (0–127)", "Pan (0–127)"), Integer.toString(pan[0]), true);
        EditText vu2 = h.edit(body, "U2 " + I18n.t("Volumen (0–127)", "Volume (0–127)"), Integer.toString(v[1]), true);
        EditText pu2 = h.edit(body, "U2 " + I18n.t("Paneo (0–127)", "Pan (0–127)"), Integer.toString(pan[1]), true);
        EditText vl = h.edit(body, "L " + I18n.t("Volumen (0–127)", "Volume (0–127)"), Integer.toString(v[2]), true);
        EditText pl = h.edit(body, "L " + I18n.t("Paneo (0–127)", "Pan (0–127)"), Integer.toString(pan[2]), true);

        slotSp.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            public void onNothingSelected(AdapterView<?> parent) {}
            public void onItemSelected(AdapterView<?> parent, android.view.View view, int pos, long id) {
                RbkCodec.Slot s = bank.slots.get(pos);
                int[] sv = s.getVolumes(), sp = s.getPans();
                vu1.setText(Integer.toString(sv[0])); pu1.setText(Integer.toString(sp[0]));
                vu2.setText(Integer.toString(sv[1])); pu2.setText(Integer.toString(sp[1]));
                vl.setText(Integer.toString(sv[2])); pl.setText(Integer.toString(sp[2]));
            }
        });

        h.button(body, I18n.t("Aplicar cambios a esta ranura", "Apply edits to this slot"), () -> {
            RbkCodec.Slot s = bank.slots.get(slotSp.getSelectedItemPosition());
            s.setVolumes(Integer.parseInt(vu1.getText().toString().trim()),
                Integer.parseInt(vu2.getText().toString().trim()),
                Integer.parseInt(vl.getText().toString().trim()));
            s.setPans(Integer.parseInt(pu1.getText().toString().trim()),
                Integer.parseInt(pu2.getText().toString().trim()),
                Integer.parseInt(pl.getText().toString().trim()));
            app.status = I18n.f("Ranura RBK %d actualizada.", "RBK slot %d updated.", slotSp.getSelectedItemPosition() + 1);
            h.refreshUi();
        });
        h.button(body, I18n.t("Guardar banco .RBK...", "Save .RBK bank..."), () -> {
            byte[] out = RbkCodec.build(bank);
            app.publish(out, app.loadedRbkName.isEmpty() ? "BANK.RBK" : app.loadedRbkName, "application/octet-stream");
            h.savePrepared();
        });
    }

    private static String patchName(ToneApp app, String model, int bank, int prog) {
        Catalog.Instrument i = app.ctxCatalog.lookup(model, bank, prog);
        return i != null ? i.name : ("B" + bank + ":P" + prog);
    }
}
