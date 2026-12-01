package org.tonemutant.android;

import android.content.ContentResolver;
import android.net.Uri;
import java.io.IOException;
import java.io.OutputStream;

/** Explicit truncation; the overload with a mode is available since Android API 3. */
public final class DocumentFiles {
    private DocumentFiles() {}
    public static void write(ContentResolver resolver, Uri uri, byte[] bytes) throws IOException {
        try (OutputStream out = resolver.openOutputStream(uri, "wt")) {
            if (out == null) throw new IOException(I18n.t("No se pudo abrir el destino", "Could not open destination"));
            out.write(bytes);
        }
    }
}
