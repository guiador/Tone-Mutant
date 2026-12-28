package org.tonemutant.android;

import java.nio.charset.StandardCharsets;
import java.util.*;

/** Pure-Java Standard MIDI + Yamaha SFF1/SFF2 CASM parser for .STY/.PRS/.BCS/.PCS files. */
public final class SmfYamaha {
    public static final Set<String> SETUP_MARKERS = new HashSet<>(Arrays.asList("SFF1", "SFF2", "SInt"));
    public static final int[] YAMAHA_DEST_CHANNELS = {8, 9, 10, 11, 12, 13, 14, 15};
    public static final Map<Integer, String> YAMAHA_CHANNEL_PART;
    static {
        Map<Integer, String> m = new LinkedHashMap<>();
        m.put(8, "perc"); m.put(9, "drum"); m.put(10, "bass");
        m.put(11, "chord1"); m.put(12, "chord2"); m.put(13, "chord3");
        m.put(14, "chord4"); m.put(15, "chord5");
        YAMAHA_CHANNEL_PART = Collections.unmodifiableMap(m);
    }

    public static final class Ev {
        public final int tick, ch, a, b, meta;
        public final String kind; // note_on note_off cc pc pb meta sysex
        public final byte[] data;
        public Ev(int tick, String kind, int ch, int a, int b, int meta, byte[] data) {
            this.tick = tick; this.kind = kind; this.ch = ch;
            this.a = a; this.b = b; this.meta = meta; this.data = data;
        }
    }

    public static final class Section {
        public final String name;
        public final int start, end;
        public Section(String name, int start, int end) { this.name = name; this.start = start; this.end = end; }
    }

    public static final class Ctab {
        public final String section, name, kind;
        public final int srcChannel;
        public final byte[] raw;
        public Ctab(String section, int srcChannel, String name, byte[] raw, String kind) {
            this.section = section; this.srcChannel = srcChannel; this.name = name; this.raw = raw; this.kind = kind;
        }
        public int destChannel() { return raw.length > 9 ? (raw[9] & 0xFF) : srcChannel; }
        public int noteMute() { return raw.length >= 13 ? (((raw[11] & 0xFF) << 8) | (raw[12] & 0xFF)) & 0x0FFF : 0x0FFF; }
        public int sourceRoot() { return (raw.length >= 19 && (raw[18] & 0xFF) < 12) ? (raw[18] & 0xFF) : 0; }
        public int sourceChord() { return raw.length >= 20 ? (raw[19] & 0xFF) : 2; }
        public int ntr() { return ("Ctab".equals(kind) && raw.length >= 21) ? (raw[20] & 0xFF) : 0; }
        public int ntt() { return ("Ctab".equals(kind) && raw.length >= 22) ? (raw[21] & 0xFF) : 0; }
        public Integer highKey() { return ("Ctab".equals(kind) && raw.length >= 23 && (raw[22] & 0xFF) < 12) ? (raw[22] & 0xFF) : null; }
        public int lowLimit() { return ("Ctab".equals(kind) && raw.length >= 24) ? (raw[23] & 0xFF) : 0; }
        public int highLimit() { return ("Ctab".equals(kind) && raw.length >= 25) ? (raw[24] & 0xFF) : 127; }
        public int retrigger() { return ("Ctab".equals(kind) && raw.length >= 26) ? (raw[25] & 0xFF) : 1; }
    }

    public static final class Style {
        public String name = "STYLE";
        public int division = 480;
        public List<Ev> events = new ArrayList<>();
        public List<Section> sections = new ArrayList<>();
        public List<Ctab> ctabs = new ArrayList<>();
        public double tempoBpm = 120.0;
        public int numerator = 4, denominator = 4;
        public String sffVersion = "";
        public int ticksPerBar() { return Math.max(1, (division * 4 * numerator) / Math.max(1, denominator)); }
        public List<Section> musicalSections() {
            List<Section> out = new ArrayList<>();
            for (Section s : sections) if (!SETUP_MARKERS.contains(s.name) && s.end > s.start) out.add(s);
            return out;
        }
    }

    private static int u16be(byte[] d, int o) { return ((d[o] & 0xFF) << 8) | (d[o + 1] & 0xFF); }
    private static int u32be(byte[] d, int o) {
        return ((d[o] & 0xFF) << 24) | ((d[o + 1] & 0xFF) << 16) | ((d[o + 2] & 0xFF) << 8) | (d[o + 3] & 0xFF);
    }

    private static int[] readVlq(byte[] buf, int i) {
        int v = 0;
        while (i < buf.length) {
            int b = buf[i++] & 0xFF;
            v = (v << 7) | (b & 0x7F);
            if ((b & 0x80) == 0) break;
        }
        return new int[]{v, i};
    }

    private static void readTrack(byte[] data, int start, int end, List<Ev> out) {
        int i = start, tick = 0, running = -1;
        while (i < end) {
            int[] vlq = readVlq(data, i);
            tick += vlq[0];
            i = vlq[1];
            if (i >= end) break;
            int st = data[i] & 0xFF;
            if (st < 0x80) {
                if (running < 0) break;
                st = running;
            } else {
                i++;
                running = st < 0xF0 ? st : -1;
            }
            if (st == 0xFF) {
                if (i >= end) break;
                int mt = data[i++] & 0xFF;
                int[] l = readVlq(data, i);
                i = l[1];
                int len = Math.min(l[0], end - i);
                byte[] payload = Arrays.copyOfRange(data, i, i + len);
                out.add(new Ev(tick, "meta", -1, 0, 0, mt, payload));
                i += len;
                if (mt == 0x2F) break;
            } else if (st == 0xF0 || st == 0xF7) {
                int[] l = readVlq(data, i);
                i = l[1];
                int len = Math.min(l[0], end - i);
                out.add(new Ev(tick, "sysex", -1, st, 0, -1, Arrays.copyOfRange(data, i, i + len)));
                i += len;
            } else {
                int hi = st & 0xF0, ch = st & 0x0F;
                if (hi == 0xC0 || hi == 0xD0) {
                    if (i >= end) break;
                    out.add(new Ev(tick, hi == 0xC0 ? "pc" : "cat", ch, data[i++] & 0xFF, 0, -1, null));
                } else {
                    if (i + 1 >= end) break;
                    int a = data[i++] & 0xFF, b = data[i++] & 0xFF;
                    if (hi == 0x90 && b == 0) hi = 0x80;
                    String kind;
                    if (hi == 0x80) kind = "note_off";
                    else if (hi == 0x90) kind = "note_on";
                    else if (hi == 0xB0) kind = "cc";
                    else if (hi == 0xE0) kind = "pb";
                    else kind = "at";
                    out.add(new Ev(tick, kind, ch, a, b, -1, null));
                }
            }
        }
    }

    private static void parseCasm(byte[] data, int start, int end, List<Ctab> out) {
        int i = start;
        while (i + 8 <= end) {
            String tag = new String(data, i, 4, StandardCharsets.ISO_8859_1);
            int sz = u32be(data, i + 4);
            int sStart = i + 8, sEnd = Math.min(end, sStart + Math.max(0, sz));
            i = sEnd;
            if (!"CSEG".equals(tag)) continue;
            List<String> sections = new ArrayList<>();
            int j = sStart;
            while (j + 8 <= sEnd) {
                String stag = new String(data, j, 4, StandardCharsets.ISO_8859_1);
                int ssz = u32be(data, j + 4);
                int bStart = j + 8, bEnd = Math.min(sEnd, bStart + Math.max(0, ssz));
                j = bEnd;
                if ("Sdec".equals(stag)) {
                    String list = new String(data, bStart, bEnd - bStart, StandardCharsets.ISO_8859_1);
                    for (String s : list.split(",")) {
                        String t = s.trim();
                        if (!t.isEmpty()) sections.add(t);
                    }
                } else if ("Ctab".equals(stag) || "Ctb2".equals(stag)) {
                    int blen = bEnd - bStart;
                    if (blen < 9) continue;
                    byte[] raw = Arrays.copyOfRange(data, bStart, bEnd);
                    int src = raw[0] & 0xFF;
                    String nm = new String(raw, 1, 8, StandardCharsets.ISO_8859_1).replace("\0", "").trim();
                    if (sections.isEmpty()) out.add(new Ctab("?", src, nm, raw, stag));
                    else for (String sec : sections) out.add(new Ctab(sec, src, nm, raw, stag));
                }
            }
        }
    }

    public static Style parse(byte[] data, String name) {
        if (data == null || data.length < 14 || data[0] != 'M' || data[1] != 'T' || data[2] != 'h' || data[3] != 'd') {
            throw new IllegalArgumentException("No es un archivo de estilo Yamaha (.STY/SMF) válido");
        }
        Style st = new Style();
        st.name = name != null ? name : "STYLE";
        int i = 0;
        while (i + 8 <= data.length) {
            String tag = new String(data, i, 4, StandardCharsets.ISO_8859_1);
            int sz = u32be(data, i + 4);
            if (sz < 0 || i + 8 + sz > data.length) break;
            int bStart = i + 8, bEnd = bStart + sz;
            if ("MThd".equals(tag) && sz >= 6) st.division = u16be(data, bStart + 4);
            else if ("MTrk".equals(tag)) readTrack(data, bStart, bEnd, st.events);
            else if ("CASM".equals(tag)) parseCasm(data, bStart, bEnd, st.ctabs);
            i = bEnd;
        }
        st.events.sort(Comparator.comparingInt(e -> e.tick));

        List<int[]> markerTicks = new ArrayList<>();
        List<String> markerNames = new ArrayList<>();
        int maxTick = 0;
        for (Ev e : st.events) {
            if (e.tick > maxTick) maxTick = e.tick;
            if (!"meta".equals(e.kind)) continue;
            if (e.meta == 0x06) {
                String m = new String(e.data, StandardCharsets.ISO_8859_1).trim();
                if (m.startsWith("SFF")) st.sffVersion = m;
                markerTicks.add(new int[]{e.tick});
                markerNames.add(m);
            } else if (e.meta == 0x51 && e.tick == 0 && e.data.length == 3) {
                int us = ((e.data[0] & 0xFF) << 16) | ((e.data[1] & 0xFF) << 8) | (e.data[2] & 0xFF);
                if (us > 0) st.tempoBpm = Math.round((60_000_000.0 / us) * 100.0) / 100.0;
            } else if (e.meta == 0x58 && e.tick == 0 && e.data.length >= 2) {
                st.numerator = e.data[0] & 0xFF;
                st.denominator = 1 << (e.data[1] & 0xFF);
            }
        }
        for (int k = 0; k < markerNames.size(); k++) {
            int start = markerTicks.get(k)[0];
            int stop = (k + 1 < markerNames.size()) ? markerTicks.get(k + 1)[0] : maxTick;
            st.sections.add(new Section(markerNames.get(k), start, stop));
        }
        return st;
    }
}
