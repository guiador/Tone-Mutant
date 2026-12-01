package org.tonemutant.android;

import java.util.Locale;

/** Runtime Spanish/English switcher supporting system locale auto-detection or explicit override. */
public final class I18n {
    public static final String MODE_AUTO = "auto";
    public static final String MODE_ES = "es";
    public static final String MODE_EN = "en";

    private static volatile String mode = MODE_AUTO;

    private I18n() {}

    public static void setMode(String value) {
        if (MODE_ES.equals(value) || MODE_EN.equals(value)) {
            mode = value;
        } else {
            mode = MODE_AUTO;
        }
    }

    public static String getMode() {
        return mode;
    }

    public static boolean isSpanish() {
        String current = mode;
        if (MODE_ES.equals(current)) return true;
        if (MODE_EN.equals(current)) return false;
        return "es".equalsIgnoreCase(Locale.getDefault().getLanguage());
    }

    public static String t(String es, String en) {
        return isSpanish() ? es : en;
    }

    public static String f(String es, String en, Object... args) {
        return String.format(isSpanish() ? new Locale("es") : Locale.ROOT, isSpanish() ? es : en, args);
    }
}
