package org.tonemutant.android;

import java.io.*;
import java.util.*;
import java.util.zip.*;

/** Reads memory backups without extracting any path to the filesystem. */
public final class MemoryBackup {
    private MemoryBackup() {}
    public static Map<Integer, byte[]> read(byte[] archive) throws IOException {
        if (archive.length > 2_000_000) throw new IOException(I18n.t("Copia ZIP demasiado grande", "ZIP backup is too large"));
        Map<Integer, byte[]> tones = new LinkedHashMap<>();
        int entries = 0, expanded = 0;
        try (ZipInputStream zip = new ZipInputStream(new ByteArrayInputStream(archive))) {
            ZipEntry entry;
            while ((entry = zip.getNextEntry()) != null) {
                if (++entries > 512) throw new IOException(I18n.t("Demasiadas entradas en ZIP", "Too many entries in ZIP"));
                String path = entry.getName().replace('\\', '/');
                String name = path.substring(path.lastIndexOf('/') + 1);
                boolean ignored = entry.isDirectory() || name.isEmpty() || name.startsWith("._");
                ByteArrayOutputStream data = new ByteArrayOutputStream();
                byte[] buffer = new byte[512];
                int count;
                while ((count = zip.read(buffer)) != -1) {
                    expanded += count;
                    if (expanded > 1_000_000) throw new IOException(I18n.t("ZIP excede el límite de datos descomprimidos", "ZIP exceeds uncompressed data limit"));
                    if (!ignored) {
                        if (data.size() + count > 492) throw new IOException(I18n.t("TON demasiado grande en ZIP", "TON file too large in ZIP"));
                        data.write(buffer, 0, count);
                    }
                }
                zip.closeEntry();
                if (ignored) continue;
                if (!name.matches("tono-(8[0-9]{2}|900)\\.ton")) throw new IOException(I18n.f("Archivo inesperado en ZIP: %s", "Unexpected file in ZIP: %s", name));
                int position = Integer.parseInt(name.substring(5, 8));
                if (position < 801 || tones.containsKey(position)) throw new IOException(I18n.t("Posición inválida o duplicada en ZIP", "Invalid or duplicate slot in ZIP"));
                try { tones.put(position, Protocol.unwrap(data.toByteArray())); }
                catch (IllegalArgumentException error) { throw new IOException(I18n.f("TON inválido en ZIP: %s", "Invalid TON in ZIP: %s", name), error); }
            }
        }
        if (tones.isEmpty()) throw new IOException(I18n.t("La copia ZIP no contiene tonos", "ZIP backup contains no tones"));
        return tones;
    }
}
