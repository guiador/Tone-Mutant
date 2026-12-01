package org.tonemutant.android;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Private in-app JSON tone library stored under app internal files without storage permissions. */
public final class ToneLibrary {
    public static final int MAX_TONES = 200;
    public static final int MAX_BYTES = 2_000_000;
    private static final String EXT = ".json";

    private final File dir;

    public ToneLibrary(File dir) {
        this.dir = dir;
    }

    public synchronized List<String> list() {
        if (!dir.exists() || !dir.isDirectory()) return Collections.emptyList();
        File[] files = dir.listFiles();
        if (files == null) return Collections.emptyList();
        List<String> names = new ArrayList<>();
        for (File file : files) {
            String name = file.getName();
            if (file.isFile() && name.endsWith(EXT) && !name.startsWith(".")) {
                names.add(name.substring(0, name.length() - EXT.length()));
            }
        }
        Collections.sort(names, String.CASE_INSENSITIVE_ORDER);
        return names;
    }

    public synchronized void save(String rawName, String json) throws IOException {
        String name = validateName(rawName);
        if (json == null || json.isEmpty()) {
            throw new IllegalArgumentException(I18n.t("El contenido JSON está vacío", "JSON content is empty"));
        }
        byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
        if (bytes.length > MAX_BYTES) {
            throw new IOException(I18n.t("Archivo demasiado grande", "File is too large"));
        }
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IOException(I18n.t("No se pudo crear la biblioteca local", "Could not create local library"));
        }
        File target = new File(dir, name + EXT);
        if (!target.exists() && list().size() >= MAX_TONES) {
            throw new IOException(I18n.f("Límite de %d tonos en la biblioteca alcanzado", "Library limit of %d tones reached", MAX_TONES));
        }
        File temp = File.createTempFile(".tone-", ".tmp", dir);
        try {
            try (FileOutputStream out = new FileOutputStream(temp)) {
                out.write(bytes);
                out.getFD().sync();
            }
            if (!temp.renameTo(target)) {
                if (target.exists() && !target.delete()) {
                    throw new IOException(I18n.t("No se pudo reemplazar el tono en la biblioteca", "Could not replace tone in library"));
                }
                if (!temp.renameTo(target)) {
                    throw new IOException(I18n.t("No se pudo guardar el tono en la biblioteca", "Could not save tone to library"));
                }
            }
        } finally {
            if (temp.exists()) {
                // Best-effort cleanup if rename failed
                temp.delete();
            }
        }
    }

    public synchronized String load(String rawName) throws IOException {
        String name = validateName(rawName);
        File target = new File(dir, name + EXT);
        if (!target.isFile()) {
            throw new FileNotFoundException(I18n.t("No se encontró el tono en la biblioteca", "Tone not found in library"));
        }
        byte[] bytes = ToneApp.read(new FileInputStream(target), MAX_BYTES);
        return new String(bytes, StandardCharsets.UTF_8);
    }

    public synchronized boolean delete(String rawName) {
        String name = validateName(rawName);
        File target = new File(dir, name + EXT);
        return target.isFile() && target.delete();
    }

    public static String validateName(String rawName) {
        String name = rawName == null ? "" : rawName.trim();
        if (name.isEmpty() || name.length() > 64) {
            throw new IllegalArgumentException(I18n.t("Use un nombre de 1 a 64 caracteres", "Use a name between 1 and 64 characters"));
        }
        if (name.startsWith(".") || name.contains("..") || name.contains("/") || name.contains("\\") || name.contains(":")) {
            throw new IllegalArgumentException(I18n.t("Nombre no permitido para la biblioteca", "Invalid library tone name"));
        }
        for (int i = 0; i < name.length(); i++) {
            char ch = name.charAt(i);
            if (ch < 32 || ch == '<' || ch == '>' || ch == '"' || ch == '|' || ch == '?' || ch == '*') {
                throw new IllegalArgumentException(I18n.t("El nombre contiene caracteres no permitidos", "Name contains disallowed characters"));
            }
        }
        return name;
    }
}
