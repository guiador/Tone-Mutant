package org.tonemutant.android;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Pure-Java Casio CT-X .AC7 binary reader, writer, inspector, scratch builder, and editor. */
public final class Ac7Codec {
    public static final byte[] MAGIC = "AC07".getBytes(StandardCharsets.US_ASCII);
    public static final int PPQN = 96;
    public static final int END = 0xFC;
    public static final int META = 0xFF;
    public static final int DRUM_BANK = 120;
    public static final int MIXR_PARTS = 8;

    public static final String[] PART_ROLES = {"perc", "drum", "bass", "chord1", "chord2", "chord3", "chord4", "chord5"};
    public static final String[] ELEMENT_ROLES = {
        "Intro1", "Variation1", "Variation2", "Fill1", "Fill2", "Ending1",
        "Intro2", "Variation3", "Variation4", "Fill3", "Fill4", "Ending2"
    };
    public static final int[] DEFAULT_CODES = {0x0F, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06};

    private static int nibbleToPart(int nib) {
        if (nib == 0x0F) return 0;
        if (nib >= 0 && nib <= 6) return nib + 1;
        return nib;
    }

    public static int partIndex(String role) {
        for (int i = 0; i < PART_ROLES.length; i++) if (PART_ROLES[i].equals(role)) return i;
        return -1;
    }

    public static int ticksPerBar(int num, int den) { return (PPQN * 4 * num) / Math.max(1, den); }

    public static int meterCode(int num, int den) {
        if (num == 4 && den == 4) return 0x22;
        if (num == 6 && den == 8) return 0x33;
        if (num == 3 && den == 4) return 0x1A;
        if (den == 4 && num >= 2 && num <= 8) return (num << 3) | 2;
        if (den == 8 && num >= 2 && num <= 16) return (num << 3) | 3;
        return 0x22;
    }

    public static int[] meterFromCode(int code) {
        int num = code >> 3;
        int den = 1 << (code & 0x07);
        return num > 0 ? new int[]{num, den} : new int[]{4, 4};
    }

    public static final class Frame {
        public final int dt, code, val;
        public Frame(int dt, int code, int val) { this.dt = dt & 0xFF; this.code = code & 0xFF; this.val = val & 0xFF; }
        public boolean isNote() { return code > 0 && code < 0x80; }
    }

    public static final class NoteEvent {
        public final int tick, dur, key, vel;
        public NoteEvent(int tick, int dur, int key, int vel) {
            this.tick = tick; this.dur = dur; this.key = key; this.vel = vel;
        }
    }

    public static final class CtrlEvent {
        public final int tick, code, val;
        public CtrlEvent(int tick, int code, int val) {
            this.tick = tick; this.code = code & 0xFF; this.val = val & 0xFF;
        }
    }

    public static final class Track {
        public int code;
        public List<Frame> frames = new ArrayList<>();
        public String section; // "DRUM" or "OTHR"
        public Integer streamIdx;
        public byte[] rawBytes;
        public byte[] starter; // 3-byte OTHR header

        public Track(int code, String section, Integer streamIdx, byte[] rawBytes, byte[] starter) {
            this.code = code & 0xFF; this.section = section;
            this.streamIdx = streamIdx; this.rawBytes = rawBytes; this.starter = starter;
        }

        public int part() { return nibbleToPart(code & 0x0F); }
        public String role() { int p = part(); return p >= 0 && p < PART_ROLES.length ? PART_ROLES[p] : "part" + p; }
        public boolean inDrumSection() { return "DRUM".equals(section); }

        public List<NoteEvent> notes() {
            List<NoteEvent> out = new ArrayList<>();
            Map<Integer, Deque<int[]>> open = new HashMap<>();
            int t = 0;
            for (Frame f : frames) {
                t += (f.code == META) ? (f.dt + (f.val << 8)) : f.dt;
                if (!f.isNote()) continue;
                if (f.val > 0) {
                    open.computeIfAbsent(f.code, k -> new ArrayDeque<>()).addLast(new int[]{t, f.val});
                } else {
                    Deque<int[]> q = open.get(f.code);
                    if (q != null && !q.isEmpty()) {
                        int[] s = q.removeFirst();
                        out.add(new NoteEvent(s[0], Math.max(1, t - s[0]), f.code, s[1]));
                    }
                }
            }
            for (Map.Entry<Integer, Deque<int[]>> e : open.entrySet()) {
                for (int[] s : e.getValue()) out.add(new NoteEvent(s[0], 24, e.getKey(), s[1]));
            }
            out.sort(Comparator.comparingInt((NoteEvent n) -> n.tick).thenComparingInt(n -> n.key));
            return out;
        }

        public int totalTicks() {
            int sum = 0;
            for (Frame f : frames) sum += (f.code == META) ? (f.dt + (f.val << 8)) : f.dt;
            return sum;
        }
    }

    public static final class Element {
        public int index;
        public byte[] raw;
        public int bars;
        public List<Integer> codes;
        public List<Track> tracks = new ArrayList<>();

        public Element(int index, byte[] raw, int bars, List<Integer> codes) {
            this.index = index; this.raw = raw; this.bars = bars; this.codes = codes;
        }

        public String role() { return index < ELEMENT_ROLES.length ? ELEMENT_ROLES[index] : "Element" + index; }
        public Track track(String role) {
            for (Track t : tracks) if (t.role().equals(role)) return t;
            return null;
        }
    }

    public static final class Ac7 {
        public byte[] dirHead;
        public byte[] fileParams;
        public int unused18 = 0xFFFFFFFF;
        public int base = 0x1C;
        public byte[] mixr;
        public byte[] drumHead;
        public byte[] othrHead;
        public List<Element> elements = new ArrayList<>();
        public List<byte[]> drumStreams = new ArrayList<>();
        public List<byte[]> othrStreams = new ArrayList<>();

        public String name() {
            for (int[] tv : readTlvBounds(fileParams, 0, fileParams.length)) {
                if (tv[0] == 0x00) {
                    String s = new String(fileParams, tv[1], tv[2], StandardCharsets.ISO_8859_1);
                    int nul = s.indexOf(0);
                    if (nul >= 0) s = s.substring(0, nul);
                    return s.trim();
                }
            }
            return "";
        }

        public int tempo() {
            for (int[] tv : readTlvBounds(fileParams, 0, fileParams.length)) {
                if (tv[0] == 0x02 && tv[2] >= 1) return fileParams[tv[1]] & 0xFF;
            }
            return 120;
        }

        public int[] meter() {
            for (int[] tv : readTlvBounds(fileParams, 0, fileParams.length)) {
                if (tv[0] == 0x01 && tv[2] >= 1) return meterFromCode(fileParams[tv[1]] & 0xFF);
            }
            return new int[]{4, 4};
        }

        public List<Track> tracksIn(String section) {
            boolean wantDrum = "DRUM".equals(section);
            List<Track> list = new ArrayList<>();
            boolean allHaveIdx = true;
            Set<Integer> seen = new HashSet<>();
            for (Element el : elements) {
                for (Track t : el.tracks) {
                    if (t.inDrumSection() == wantDrum) {
                        list.add(t);
                        if (t.streamIdx == null || !seen.add(t.streamIdx)) allHaveIdx = false;
                    }
                }
            }
            if (allHaveIdx) list.sort(Comparator.comparingInt(t -> t.streamIdx));
            return list;
        }
    }

    private static List<int[]> readTlvBounds(byte[] data, int start, int end) {
        List<int[]> out = new ArrayList<>();
        int o = start;
        while (o < end) {
            int pid = data[o] & 0xFF;
            if (pid == META || o + 1 >= end) break;
            int ln = data[o + 1] & 0xFF;
            if (o + 2 + ln > end) break;
            out.add(new int[]{pid, o + 2, ln});
            o += 2 + ln;
        }
        return out;
    }

    private static int u16le(byte[] d, int off) { return (d[off] & 0xFF) | ((d[off + 1] & 0xFF) << 8); }
    private static int u32le(byte[] d, int off) {
        return (d[off] & 0xFF) | ((d[off + 1] & 0xFF) << 8)
            | ((d[off + 2] & 0xFF) << 16) | ((d[off + 3] & 0xFF) << 24);
    }
    private static void put16le(byte[] d, int off, int v) {
        d[off] = (byte) (v & 0xFF); d[off + 1] = (byte) ((v >> 8) & 0xFF);
    }
    private static void put32le(byte[] d, int off, int v) {
        d[off] = (byte) (v & 0xFF); d[off + 1] = (byte) ((v >> 8) & 0xFF);
        d[off + 2] = (byte) ((v >> 16) & 0xFF); d[off + 3] = (byte) ((v >> 24) & 0xFF);
    }

    private static int[][] readSectionSpans(byte[] data, int off) {
        int ln = u16le(data, off + 4);
        int cnt = u16le(data, off + 8);
        int[][] spans = new int[cnt][2];
        int[] tbl = new int[cnt];
        for (int i = 0; i < cnt; i++) tbl[i] = u32le(data, off + 10 + 4 * i);
        for (int i = 0; i < cnt; i++) {
            int start = tbl[i];
            int stop = (i + 1 < cnt) ? tbl[i + 1] : (off + ln);
            spans[i][0] = start;
            spans[i][1] = Math.max(0, stop - start);
        }
        return spans;
    }

    private static int[] readStreamIndices(byte[] data, int off, int len) {
        int n = len / 2;
        int[] out = new int[n];
        for (int i = 0; i < n; i++) {
            out[i] = (data[off + 2 * i] & 0xFF) | ((data[off + 2 * i + 1] & 0x7F) << 8);
        }
        return out;
    }

    private static List<Frame> parseFrames(byte[] data, int off, int size) {
        List<Frame> out = new ArrayList<>();
        if (size % 3 != 0) return out;
        for (int p = off; p < off + size; p += 3) {
            out.add(new Frame(data[p] & 0xFF, data[p + 1] & 0xFF, data[p + 2] & 0xFF));
        }
        return out;
    }

    private static Set<Integer> drumPositions(List<Integer> codes, int[] idx, int di, int oi, int totalD, int totalO) {
        int n = codes.size();
        Set<Integer> drumish = new HashSet<>();
        for (int j = 0; j < n; j++) {
            int part = nibbleToPart(codes.get(j) & 0x0F);
            if (part == 0 || part == 1) drumish.add(j);
        }
        if (idx.length != n) return drumish;
        List<Integer> fits = new ArrayList<>();
        for (int k = 0; k <= n; k++) {
            if (di + k > totalD || oi + (n - k) > totalO) continue;
            if (isRange(idx, 0, k, di) && isRange(idx, k, n, oi)) fits.add(k);
        }
        if (fits.isEmpty()) return drumish;
        int bestK = fits.get(0);
        int bestScore = Integer.MAX_VALUE;
        for (int k : fits) {
            boolean exact = isOrderedRange(idx, 0, k, di) && isOrderedRange(idx, k, n, oi);
            int score = (exact ? 0 : 1000) + Math.abs(k - drumish.size());
            if (score < bestScore) { bestScore = score; bestK = k; }
        }
        Set<Integer> out = new HashSet<>();
        for (int j = 0; j < bestK; j++) out.add(j);
        return out;
    }

    private static boolean isRange(int[] idx, int from, int to, int start) {
        int len = to - from;
        if (len == 0) return true;
        int[] copy = Arrays.copyOfRange(idx, from, to);
        Arrays.sort(copy);
        for (int i = 0; i < len; i++) if (copy[i] != start + i) return false;
        return true;
    }

    private static boolean isOrderedRange(int[] idx, int from, int to, int start) {
        for (int i = from; i < to; i++) if (idx[i] != start + (i - from)) return false;
        return true;
    }

    public static Ac7 parse(byte[] data) {
        if (data == null || data.length < 0x24) throw new IllegalArgumentException("Archivo AC7 demasiado corto");
        if (data[0] != 'A' || data[1] != 'C' || data[2] != '0' || data[3] != '7') {
            throw new IllegalArgumentException("No es un archivo AC7 válido (cabecera distinta de AC07)");
        }
        int size = u32le(data, 4);
        if (size != data.length) throw new IllegalArgumentException("Tamaño interno AC7 no coincide (" + size + " != " + data.length + ")");
        int base = u32le(data, 8);
        int mixrO = u32le(data, 12);
        int drumO = u32le(data, 16);
        int othrO = u32le(data, 20);
        int unused = u32le(data, 24);
        int count = data[0x22] & 0xFF;
        int tblAt = 0x23;
        int[] eoffs = new int[count];
        for (int i = 0; i < count; i++) eoffs[i] = base + u32le(data, tblAt + 4 * i);

        Ac7 a = new Ac7();
        a.base = base;
        a.unused18 = unused;
        a.dirHead = Arrays.copyOfRange(data, base, tblAt);
        a.fileParams = Arrays.copyOfRange(data, tblAt + 4 * count, eoffs[0]);
        int mixrLen = u16le(data, mixrO + 4);
        a.mixr = Arrays.copyOfRange(data, mixrO, mixrO + mixrLen);
        a.drumHead = Arrays.copyOfRange(data, drumO, drumO + 8);
        a.othrHead = Arrays.copyOfRange(data, othrO, othrO + 8);

        int[][] dspans = readSectionSpans(data, drumO);
        int[][] ospans = readSectionSpans(data, othrO);
        for (int[] sp : dspans) a.drumStreams.add(Arrays.copyOfRange(data, sp[0], sp[0] + sp[1]));
        for (int[] sp : ospans) a.othrStreams.add(Arrays.copyOfRange(data, sp[0], sp[0] + sp[1]));
        int di = 0, oi = 0;
        for (int i = 0; i < count; i++) {
            int off = eoffs[i];
            int ln = u16le(data, off + 4);
            int spanEnd = (i + 1 < count) ? eoffs[i + 1] : mixrO;
            int elLen = (spanEnd > off) ? Math.max(ln, spanEnd - off) : ln;
            int bars = 1;
            List<Integer> codes = new ArrayList<>();
            int[] idx = new int[0];
            for (int[] tv : readTlvBounds(data, off + 6, off + elLen)) {
                if (tv[0] == 0x06 && tv[2] >= 1) bars = data[tv[1]] & 0xFF;
                else if (tv[0] == 0x22) {
                    for (int j = 0; j < tv[2]; j++) codes.add(data[tv[1] + j] & 0xFF);
                } else if (tv[0] == 0x20) {
                    idx = readStreamIndices(data, tv[1], tv[2]);
                }
            }
            Element el = new Element(i, Arrays.copyOfRange(data, off, off + elLen), bars, codes);
            Set<Integer> inDrum = drumPositions(codes, idx, di, oi, dspans.length, ospans.length);
            boolean useIdx = idx.length == codes.size();
            for (int j = 0; j < codes.size(); j++) {
                int c = codes.get(j);
                if (inDrum.contains(j)) {
                    int sidx = useIdx ? idx[j] : di;
                    int so = dspans[sidx][0], ss = dspans[sidx][1];
                    di++;
                    el.tracks.add(new Track(c, "DRUM", sidx, Arrays.copyOfRange(data, so, so + ss), null));
                    el.tracks.get(el.tracks.size() - 1).frames = parseFrames(data, so, ss);
                } else {
                    int sidx = useIdx ? idx[j] : oi;
                    int so = ospans[sidx][0], ss = ospans[sidx][1];
                    oi++;
                    byte[] starter = ss >= 3 ? Arrays.copyOfRange(data, so, so + 3) : null;
                    Track tr = new Track(c, "OTHR", sidx, Arrays.copyOfRange(data, so, so + ss), starter);
                    tr.frames = ss >= 3 ? parseFrames(data, so + 3, ss - 3) : parseFrames(data, so, ss);
                    el.tracks.add(tr);
                }
            }
            a.elements.add(el);
        }
        return a;
    }

    private static byte[] encodeTrackBytes(Track t) {
        if (t.rawBytes != null) return t.rawBytes;
        ByteArrayOutputStream tb = new ByteArrayOutputStream();
        if (t.starter != null) tb.write(t.starter, 0, t.starter.length);
        for (Frame f : t.frames) {
            tb.write(f.dt & 0xFF);
            tb.write(f.code & 0xFF);
            tb.write(f.val & 0xFF);
        }
        return tb.toByteArray();
    }

    private static List<byte[]> sectionBodies(Ac7 a, String section) {
        boolean wantDrum = "DRUM".equals(section);
        List<byte[]> base = wantDrum ? a.drumStreams : a.othrStreams;
        List<Track> tracks = new ArrayList<>();
        boolean allValidIdx = !base.isEmpty();
        for (Element el : a.elements) {
            for (Track t : el.tracks) {
                if (t.inDrumSection() == wantDrum) {
                    tracks.add(t);
                    if (t.streamIdx == null || t.streamIdx < 0 || t.streamIdx >= base.size()) {
                        allValidIdx = false;
                    }
                }
            }
        }
        if (allValidIdx) {
            List<byte[]> bodies = new ArrayList<>(base);
            for (Track t : tracks) {
                byte[] tb = encodeTrackBytes(t);
                if (t.rawBytes == null || !Arrays.equals(tb, bodies.get(t.streamIdx))) {
                    bodies.set(t.streamIdx, tb);
                }
            }
            return bodies;
        }
        List<byte[]> bodies = new ArrayList<>();
        for (Track t : a.tracksIn(section)) bodies.add(encodeTrackBytes(t));
        return bodies;
    }

    private static byte[] buildSection(byte[] head, List<byte[]> bodies, int[] outRelOffsets) {
        ByteArrayOutputStream bodyStream = new ByteArrayOutputStream();
        int cnt = bodies.size();
        int dataAt = 10 + 4 * cnt;
        for (int i = 0; i < cnt; i++) {
            byte[] b = bodies.get(i);
            outRelOffsets[i] = dataAt + bodyStream.size();
            bodyStream.write(b, 0, b.length);
        }
        int total = dataAt + bodyStream.size();
        byte[] out = new byte[total];
        System.arraycopy(head, 0, out, 0, 4);
        put16le(out, 4, total);
        put16le(out, 6, u16le(head, 6));
        put16le(out, 8, cnt);
        byte[] bodyBytes = bodyStream.toByteArray();
        System.arraycopy(bodyBytes, 0, out, dataAt, bodyBytes.length);
        return out;
    }

    public static byte[] build(Ac7 a) {
        int headLen = 0x1C;
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        body.write(a.dirHead, 0, a.dirHead.length);
        int tblStart = a.dirHead.length;
        byte[] tblPlaceholder = new byte[4 * a.elements.size()];
        body.write(tblPlaceholder, 0, tblPlaceholder.length);
        body.write(a.fileParams, 0, a.fileParams.length);
        int[] eoffs = new int[a.elements.size()];
        for (int i = 0; i < a.elements.size(); i++) {
            eoffs[i] = body.size();
            byte[] er = a.elements.get(i).raw;
            body.write(er, 0, er.length);
        }

        int mixrOff = headLen + body.size();
        byte[] mixrBytes = Arrays.copyOf(a.mixr, a.mixr.length);
        int[] lay = mixrLayout(mixrBytes);
        if (lay != null) {
            int mBase = lay[0], mCount = lay[1];
            for (int i = 0; i < mCount; i++) put32le(mixrBytes, 10 + 4 * i, mixrOff + mBase + 6 * i);
        }
        body.write(mixrBytes, 0, mixrBytes.length);

        List<byte[]> drumBodies = sectionBodies(a, "DRUM");
        int[] doffs = new int[drumBodies.size()];
        int drumOff = headLen + body.size();
        byte[] drumSec = buildSection(a.drumHead, drumBodies, doffs);
        body.write(drumSec, 0, drumSec.length);

        List<byte[]> othrBodies = sectionBodies(a, "OTHR");
        int[] ooffs = new int[othrBodies.size()];
        int othrOff = headLen + body.size();
        byte[] othrSec = buildSection(a.othrHead, othrBodies, ooffs);
        body.write(othrSec, 0, othrSec.length);

        byte[] bodyBytes = body.toByteArray();
        for (int i = 0; i < eoffs.length; i++) put32le(bodyBytes, tblStart + 4 * i, eoffs[i]);

        byte[] out = new byte[headLen + bodyBytes.length];
        System.arraycopy(MAGIC, 0, out, 0, 4);
        put32le(out, 4, out.length);
        put32le(out, 8, a.base);
        put32le(out, 12, mixrOff);
        put32le(out, 16, drumOff);
        put32le(out, 20, othrOff);
        put32le(out, 24, a.unused18);
        System.arraycopy(bodyBytes, 0, out, headLen, bodyBytes.length);

        for (int i = 0; i < doffs.length; i++) put32le(out, drumOff + 10 + 4 * i, drumOff + doffs[i]);
        for (int i = 0; i < ooffs.length; i++) put32le(out, othrOff + 10 + 4 * i, othrOff + ooffs[i]);
        return out;
    }

    public static List<Frame> cleanTrackPrefix(String role, boolean inDrum, boolean hasNotes) {
        List<Frame> p = new ArrayList<>();
        p.add(new Frame(0, 0xE5, 0x00));
        if (!hasNotes) return p;
        p.add(new Frame(0, 0xB5, 0x7F));
        if (!inDrum) p.add(new Frame(0, 0xE6, "bass".equals(role) ? 0x3C : 0x54));
        return p;
    }

    public static byte[] makeOthrStarter(String role, String elementRole, Integer table, Integer brk, Integer inv, Integer retrig, Integer froot) {
        boolean isIE = elementRole.startsWith("Intro") || elementRole.startsWith("Ending");
        int conv = table != null ? Math.max(0, Math.min(14, table)) : (isIE ? 0x0B : ("bass".equals(role) ? 0x00 : 0x02));
        int b = brk != null ? (brk & 0x0F) : ("bass".equals(role) ? 4 : 7);
        int iv = inv != null ? Math.max(0, Math.min(2, inv)) : 0;
        int rt = retrig != null ? (retrig & 0x03) : 0;
        int fr = froot != null ? (froot != 0 ? 1 : 0) : ("bass".equals(role) ? 1 : 0);
        int low = "bass".equals(role) ? 28 : 0;
        int x2 = (b << 4) | (iv << 2) | rt;
        int x3 = (fr << 7) | low;
        return new byte[]{(byte) conv, (byte) x2, (byte) x3};
    }

    public static List<Frame> encodeTrack(List<NoteEvent> notes, List<Frame> prefix, int totalTicks, boolean isDrum, List<CtrlEvent> ctrls) {
        List<int[]> evs = new ArrayList<>(); // [tick, order, code, val]
        for (NoteEvent n : notes) {
            int vel = n.vel & 0x7F;
            if (vel > 0) evs.add(new int[]{n.tick, 2, n.key & 0x7F, vel});
            if (!isDrum) evs.add(new int[]{n.tick + n.dur, 0, n.key & 0x7F, 0});
        }
        if (!isDrum && ctrls != null) {
            for (CtrlEvent c : ctrls) evs.add(new int[]{c.tick, 1, c.code & 0xFF, c.val & 0xFF});
        }
        evs.sort(Comparator.comparingInt((int[] e) -> e[0]).thenComparingInt(e -> e[1]));

        List<Frame> frames = new ArrayList<>(prefix);
        int t = 0;
        for (int[] e : evs) {
            int gap = Math.max(0, e[0] - t);
            while (gap > 0xFF) {
                int chunk = Math.min(0xFFFF, gap);
                frames.add(new Frame(chunk & 0xFF, META, (chunk >> 8) & 0xFF));
                gap -= chunk;
            }
            frames.add(new Frame(gap, e[2], e[3]));
            t = e[0];
        }
        int gap = Math.max(0, totalTicks - t);
        while (gap > 0xFF) {
            int chunk = Math.min(0xFFFF, gap);
            frames.add(new Frame(chunk & 0xFF, META, (chunk >> 8) & 0xFF));
            gap -= chunk;
        }
        frames.add(new Frame(gap, END, 0));
        if (frames.size() % 2 != 0) frames.add(new Frame(0, META, 0));
        return frames;
    }

    public static int stripDrumOverrides(Element el) {
        byte[] raw = el.raw;
        if (raw.length < 8) return 0;
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(raw, 0, 6);
        int o = 6, removed = 0;
        boolean seenFe = false;
        while (o < raw.length) {
            int pid = raw[o] & 0xFF;
            if (pid == META || o + 1 >= raw.length) {
                out.write(raw, o, raw.length - o);
                break;
            }
            int ln = raw[o + 1] & 0xFF;
            int end = o + 2 + ln;
            if (end > raw.length) {
                out.write(raw, o, raw.length - o);
                break;
            }
            if (pid == 0xFE) {
                seenFe = true;
                out.write(raw, o, 2 + ln);
            } else if (seenFe && (pid == 0x31 || pid == 0x32 || pid == 0x33)) {
                removed++;
            } else {
                out.write(raw, o, 2 + ln);
            }
            o = end;
        }
        if (removed > 0) {
            byte[] res = out.toByteArray();
            put16le(res, 4, res.length);
            el.raw = res;
        }
        return removed;
    }

    public static Ac7 buildScratchAc7(String name, double tempoBpm, int num, int den, Map<String, Integer> barsByEl) {
        int[] defBars = {2, 4, 4, 1, 1, 2};
        int mcode = meterCode(num, den);
        int tpb = ticksPerBar(num, den);
        int tempoByte = Math.max(20, Math.min(255, (int) Math.round(tempoBpm)));
        String cleanName = (name == null || name.isEmpty() ? "RHYTHM" : name);
        byte[] ascii = cleanName.getBytes(StandardCharsets.US_ASCII);
        byte[] name12 = new byte[12];
        Arrays.fill(name12, (byte) ' ');
        System.arraycopy(ascii, 0, name12, 0, Math.min(12, ascii.length));
        byte[] fp = new byte[22];
        fp[0] = 0x00; fp[1] = 0x0C;
        System.arraycopy(name12, 0, fp, 2, 12);
        fp[14] = 0x01; fp[15] = 0x01; fp[16] = (byte) mcode;
        fp[17] = 0x02; fp[18] = 0x01; fp[19] = (byte) tempoByte;
        fp[20] = (byte) META; fp[21] = 0x00;

        Ac7 a = new Ac7();
        a.fileParams = fp;
        a.drumHead = new byte[]{'D', 'R', 'U', 'M', 0, 0, 0, 0};
        a.othrHead = new byte[]{'O', 'T', 'H', 'R', 0, 0, 0, 0};

        int elBytesTotal = 0;
        for (int e = 0; e < 6; e++) {
            String elRole = ELEMENT_ROLES[e];
            int bars = barsByEl != null && barsByEl.containsKey(elRole) ? barsByEl.get(elRole) : defBars[e];
            bars = Math.max(1, Math.min(255, bars));
            byte[] elRaw = new byte[63];
            System.arraycopy("ELMT".getBytes(StandardCharsets.US_ASCII), 0, elRaw, 0, 4);
            put16le(elRaw, 4, 63);
            int p = 6;
            elRaw[p++] = 0x01; elRaw[p++] = 0x01; elRaw[p++] = (byte) mcode;
            elRaw[p++] = 0x06; elRaw[p++] = 0x01; elRaw[p++] = (byte) bars;
            elRaw[p++] = 0x07; elRaw[p++] = 0x01; elRaw[p++] = 8;
            elRaw[p++] = 0x20; elRaw[p++] = 16;
            for (int k = 0; k < 2; k++) { put16le(elRaw, p, (2 * e + k) | 0x8000); p += 2; }
            for (int k = 0; k < 6; k++) { put16le(elRaw, p, (6 * e + k) | 0x8000); p += 2; }
            elRaw[p++] = 0x21; elRaw[p++] = 16;
            for (int k = 0; k < 8; k++) { put16le(elRaw, p, (8 * e + k) | 0x8000); p += 2; }
            elRaw[p++] = 0x22; elRaw[p++] = 8;
            for (int c : DEFAULT_CODES) elRaw[p++] = (byte) c;
            elRaw[p++] = (byte) META; elRaw[p] = 0x00;

            List<Integer> codeList = new ArrayList<>();
            for (int c : DEFAULT_CODES) codeList.add(c);
            Element el = new Element(e, elRaw, bars, codeList);
            int total = bars * tpb;
            for (int k = 0; k < 8; k++) {
                boolean inDrum = k < 2;
                String role = PART_ROLES[k];
                int sidx = inDrum ? (2 * e + k) : (6 * e + (k - 2));
                byte[] st = inDrum ? null : makeOthrStarter(role, elRole, null, null, null, null, null);
                Track tr = new Track(DEFAULT_CODES[k], inDrum ? "DRUM" : "OTHR", sidx, null, st);
                tr.frames = encodeTrack(Collections.emptyList(), cleanTrackPrefix(role, inDrum, false), total, inDrum, null);
                el.tracks.add(tr);
            }
            a.elements.add(el);
            elBytesTotal += elRaw.length;
        }

        int commonSize = 7 + 24 + fp.length + elBytesTotal;
        a.dirHead = new byte[]{(byte) 0xFF, (byte) 0xFF, (byte) 0xFF, 0x07, (byte) (commonSize & 0xFF), (byte) ((commonSize >> 8) & 0xFF), 6};

        int count = 6 * MIXR_PARTS;
        int mixrBase = 10 + 4 * count;
        int mixrSize = mixrBase + 6 * count;
        int mixrOff = 0x1C + commonSize;
        byte[] mixr = new byte[mixrSize];
        System.arraycopy("MIXR".getBytes(StandardCharsets.US_ASCII), 0, mixr, 0, 4);
        put32le(mixr, 4, mixrSize);
        put16le(mixr, 8, count);
        for (int i = 0; i < count; i++) put32le(mixr, 10 + 4 * i, mixrOff + mixrBase + 6 * i);
        for (int e = 0; e < 6; e++) {
            for (int k = 0; k < MIXR_PARTS; k++) {
                int o = mixrBase + 6 * (e * MIXR_PARTS + k);
                mixr[o] = 0;
                mixr[o + 1] = (byte) (k < 2 ? DRUM_BANK : 0);
                mixr[o + 2] = 100; mixr[o + 3] = 64; mixr[o + 4] = 40; mixr[o + 5] = 0;
            }
        }
        a.mixr = mixr;
        return a;
    }

    private static int[] mixrLayout(byte[] m) {
        if (m == null || m.length < 10 || m[0] != 'M' || m[1] != 'I' || m[2] != 'X' || m[3] != 'R') return null;
        int count = u16le(m, 8);
        int base = 10 + 4 * count;
        if (count == 0 || base + 6 * count > m.length) return null;
        return new int[]{base, count};
    }

    public static int[] mixerRow(Ac7 a, int element, int part) {
        int[] lay = mixrLayout(a.mixr);
        if (lay == null) return null;
        int i = element * MIXR_PARTS + part;
        if (i < 0 || i >= lay[1]) return null;
        int o = lay[0] + 6 * i;
        return new int[]{a.mixr[o] & 0xFF, a.mixr[o + 1] & 0xFF, a.mixr[o + 2] & 0xFF,
            a.mixr[o + 3] & 0xFF, a.mixr[o + 4] & 0xFF, a.mixr[o + 5] & 0xFF};
    }

    public static void setTone(Ac7 a, String role, int prog, int bank, Set<Integer> elements) {
        int p = partIndex(role);
        int[] lay = mixrLayout(a.mixr);
        if (p < 0 || lay == null) return;
        for (int e = 0; e < lay[1] / MIXR_PARTS; e++) {
            if (elements != null && !elements.contains(e)) continue;
            int o = lay[0] + 6 * (e * MIXR_PARTS + p);
            a.mixr[o] = (byte) Math.max(0, Math.min(127, prog));
            a.mixr[o + 1] = (byte) Math.max(0, Math.min(127, bank));
        }
    }

    public static void setMix(Ac7 a, String role, Set<Integer> elements, Integer vol, Integer pan, Integer rev, Integer cho) {
        int p = partIndex(role);
        int[] lay = mixrLayout(a.mixr);
        if (p < 0 || lay == null) return;
        for (int e = 0; e < lay[1] / MIXR_PARTS; e++) {
            if (elements != null && !elements.contains(e)) continue;
            int o = lay[0] + 6 * (e * MIXR_PARTS + p);
            if (vol != null) a.mixr[o + 2] = (byte) Math.max(0, Math.min(127, vol));
            if (pan != null) a.mixr[o + 3] = (byte) Math.max(0, Math.min(127, pan));
            if (rev != null) a.mixr[o + 4] = (byte) Math.max(0, Math.min(127, rev));
            if (cho != null) a.mixr[o + 5] = (byte) Math.max(0, Math.min(127, cho));
        }
    }

    public static void setName(Ac7 a, String name, int maxLen) {
        String clean = CtxCatalog.abbreviateRhythmName(name, maxLen);
        byte[] fp = Arrays.copyOf(a.fileParams, a.fileParams.length);
        for (int[] tv : readTlvBounds(fp, 0, fp.length)) {
            if (tv[0] == 0x00 && tv[2] >= 8) {
                byte[] ascii = clean.getBytes(StandardCharsets.US_ASCII);
                Arrays.fill(fp, tv[1], tv[1] + tv[2], (byte) 0);
                System.arraycopy(ascii, 0, fp, tv[1], Math.min(tv[2], ascii.length));
                a.fileParams = fp;
                return;
            }
        }
    }

    public static void setTempo(Ac7 a, double bpm) {
        int v = Math.max(20, Math.min(255, (int) Math.round(bpm)));
        byte[] fp = Arrays.copyOf(a.fileParams, a.fileParams.length);
        for (int[] tv : readTlvBounds(fp, 0, fp.length)) {
            if (tv[0] == 0x02 && tv[2] == 1) fp[tv[1]] = (byte) v;
        }
        a.fileParams = fp;
    }

    public static boolean setHeaderDspTlv(Ac7 a, byte[] dspTlvBytes) {
        if (dspTlvBytes == null || dspTlvBytes.length == 0) return false;
        ByteArrayOutputStream kept = new ByteArrayOutputStream();
        byte[] fp = a.fileParams;
        int o = 0;
        while (o < fp.length) {
            int pid = fp[o] & 0xFF;
            if (pid == META || o + 1 >= fp.length) break;
            int ln = fp[o + 1] & 0xFF;
            int end = o + 2 + ln;
            if (end > fp.length) break;
            if (pid < 0x40) kept.write(fp, o, 2 + ln);
            o = end;
        }
        kept.write(dspTlvBytes, 0, dspTlvBytes.length);
        kept.write(META);
        kept.write(0);
        a.fileParams = kept.toByteArray();
        if (a.dirHead != null && a.dirHead.length >= 7) {
            int elSum = 0;
            for (Element el : a.elements) elSum += el.raw.length;
            int commonSize = a.dirHead.length + 4 * a.elements.size() + a.fileParams.length + elSum;
            byte[] dh = Arrays.copyOf(a.dirHead, a.dirHead.length);
            put16le(dh, 4, commonSize);
            a.dirHead = dh;
        }
        return true;
    }

    public static void setBars(Element el, int bars) {
        byte[] raw = Arrays.copyOf(el.raw, el.raw.length);
        for (int[] tv : readTlvBounds(raw, 6, raw.length)) {
            if (tv[0] == 0x06 && tv[2] == 1) {
                raw[tv[1]] = (byte) Math.max(1, Math.min(255, bars));
                el.raw = raw;
                el.bars = Math.max(1, Math.min(255, bars));
                return;
            }
        }
    }

    public static int remapTones(Ac7 a, CtxCatalog cat, String targetModel) {
        int[] lay = mixrLayout(a.mixr);
        if (lay == null) return 0;
        int changed = 0;
        for (int i = 0; i < lay[1]; i++) {
            int o = lay[0] + 6 * i;
            int prog = a.mixr[o] & 0xFF, bank = a.mixr[o + 1] & 0xFF;
            CtxCatalog.ToneMapping m = cat.mapToneToModel(bank, prog, targetModel);
            if (!"exact".equals(m.status)) {
                a.mixr[o] = (byte) m.dstProgram;
                a.mixr[o + 1] = (byte) m.dstBank;
                changed++;
            }
        }
        return changed;
    }

    public static Ac7 adaptTo2Var(Ac7 src, String pair) {
        if (src.elements.size() < 12) return src;
        // Build clean 6-element copy picking (Intro1, VarA, VarB, FillA, FillB, Ending1)
        int[] pick;
        if ("v3_v4".equals(pair)) pick = new int[]{0, 7, 8, 9, 10, 5};
        else if ("v1_v4".equals(pair)) pick = new int[]{0, 1, 8, 3, 10, 5};
        else pick = new int[]{0, 1, 2, 3, 4, 5};

        int[] meter = src.meter();
        Map<String, Integer> bars = new HashMap<>();
        for (int i = 0; i < 6; i++) bars.put(ELEMENT_ROLES[i], src.elements.get(pick[i]).bars);
        Ac7 dst = buildScratchAc7(src.name(), src.tempo(), meter[0], meter[1], bars);
        int tpb = ticksPerBar(meter[0], meter[1]);
        for (int i = 0; i < 6; i++) {
            Element se = src.elements.get(pick[i]);
            Element de = dst.elements.get(i);
            for (int p = 0; p < 8; p++) {
                int[] row = mixerRow(src, pick[i], p);
                if (row != null) {
                    setTone(dst, PART_ROLES[p], row[0], row[1], Collections.singleton(i));
                    setMix(dst, PART_ROLES[p], Collections.singleton(i), row[2], row[3], row[4], row[5]);
                }
                Track st = se.track(PART_ROLES[p]);
                Track dt = de.tracks.get(p);
                if (st != null) {
                    dt.starter = st.starter != null ? Arrays.copyOf(st.starter, st.starter.length) : dt.starter;
                    dt.frames = encodeTrack(st.notes(), cleanTrackPrefix(dt.role(), dt.inDrumSection(), !st.notes().isEmpty()), de.bars * tpb, dt.inDrumSection(), null);
                    dt.rawBytes = null;
                }
            }
        }
        return dst;
    }

    public static Ac7[] split4Var(Ac7 src, CtxCatalog cat, String targetModel) {
        Ac7 a = adaptTo2Var(src, "v1_v2");
        Ac7 b = adaptTo2Var(src, "v3_v4");
        String base = CtxCatalog.abbreviateRhythmName(src.name(), Math.max(1, cat.displayNameLen(targetModel) - 1));
        setName(a, base + "A", cat.displayNameLen(targetModel));
        setName(b, base + "B", cat.displayNameLen(targetModel));
        remapTones(a, cat, targetModel);
        remapTones(b, cat, targetModel);
        return new Ac7[]{a, b};
    }

    public static final class AuditReport {
        public boolean hasHeaderDsp;
        public boolean hasEqFilters;
        public boolean hasDrumOverrides;
        public List<String> dspToneParts = new ArrayList<>();
        public List<String> dspDropoutParts = new ArrayList<>();
        public List<String> forcedStereoPannedParts = new ArrayList<>();
        public List<String> warnings = new ArrayList<>();
    }

    public static final class TrackSettings {
        public final int chordTable, breakpoint, inversion, retrigger, lowLimit, highLimit;
        public final boolean fRoot, found;
        public TrackSettings(int chordTable, int breakpoint, int inversion, int retrigger,
                             boolean fRoot, int lowLimit, int highLimit, boolean found) {
            this.chordTable = chordTable; this.breakpoint = breakpoint; this.inversion = inversion;
            this.retrigger = retrigger; this.fRoot = fRoot; this.lowLimit = lowLimit;
            this.highLimit = highLimit; this.found = found;
        }
    }

    private static List<Frame> trackPrefix(Track t) {
        int end = t.frames.size();
        for (int i = 0; i < t.frames.size(); i++) {
            Frame f = t.frames.get(i);
            if (f.isNote() && f.val > 0) { end = i; break; }
        }
        List<Frame> out = new ArrayList<>();
        for (int i = 0; i < end; i++) {
            Frame f = t.frames.get(i);
            if (!f.isNote() && f.code != END) out.add(new Frame(0, f.code, f.val));
        }
        return out;
    }

    private static List<CtrlEvent> extractControllers(List<Frame> frames) {
        List<CtrlEvent> out = new ArrayList<>();
        int t = 0;
        for (Frame f : frames) {
            t += (f.code == META) ? (f.dt + (f.val << 8)) : f.dt;
            boolean keep = (f.code == 0x8E || f.code == 0xB0 || f.code == 0xB5 || f.code == 0xBA || f.code == 0xBB);
            if (keep && !(f.code == 0xB5 && t == 0)) out.add(new CtrlEvent(t, f.code, f.val));
        }
        return out;
    }

    private static Track cloneTrack(Track t) {
        Track c = new Track(t.code, t.section, null,
            t.rawBytes != null ? Arrays.copyOf(t.rawBytes, t.rawBytes.length) : null,
            t.starter != null ? Arrays.copyOf(t.starter, t.starter.length) : null);
        for (Frame f : t.frames) c.frames.add(new Frame(f.dt, f.code, f.val));
        return c;
    }

    private static boolean hasSharedStreams(Ac7 a) {
        for (String sec : new String[]{"DRUM", "OTHR"}) {
            boolean wantDrum = "DRUM".equals(sec);
            Set<Integer> seen = new HashSet<>();
            for (Element el : a.elements) {
                for (Track t : el.tracks) {
                    if (t.inDrumSection() != wantDrum || t.streamIdx == null) continue;
                    if (!seen.add(t.streamIdx)) return true;
                }
            }
        }
        return false;
    }

    public static void reindexStreams(Ac7 a) {
        a.drumStreams.clear();
        a.othrStreams.clear();
        int di = 0, oi = 0;
        for (Element el : a.elements) {
            List<Track> drums = new ArrayList<>();
            List<Track> othrs = new ArrayList<>();
            for (Track t : el.tracks) {
                if (t.inDrumSection()) drums.add(t);
                else othrs.add(t);
            }
            List<Track> ordered = new ArrayList<>(drums.size() + othrs.size());
            ordered.addAll(drums);
            ordered.addAll(othrs);
            el.tracks = ordered;
            List<Integer> indices = new ArrayList<>();
            for (Track t : drums) { t.streamIdx = di; indices.add(di++); }
            for (Track t : othrs) { t.streamIdx = oi; indices.add(oi++); }
            byte[] raw = Arrays.copyOf(el.raw, el.raw.length);
            int o = 6;
            while (o + 1 < raw.length) {
                int pid = raw[o] & 0xFF;
                if (pid == META) break;
                int ln = raw[o + 1] & 0xFF;
                if (o + 2 + ln > raw.length) break;
                if (pid == 0x20 && ln == indices.size() * 2) {
                    for (int i = 0; i < indices.size(); i++) put16le(raw, o + 2 + 2 * i, indices.get(i) | 0x8000);
                } else if (pid == 0x22 && ln == ordered.size()) {
                    for (int i = 0; i < ordered.size(); i++) raw[o + 2 + i] = (byte) (ordered.get(i).code & 0xFF);
                }
                o += 2 + ln;
            }
            el.raw = raw;
            List<Integer> newCodes = new ArrayList<>();
            for (Track t : ordered) newCodes.add(t.code);
            el.codes = newCodes;
        }
    }

    public static Ac7 deepCopy(Ac7 src) {
        return parse(build(src));
    }

    public static Ac7 swapVariationBlocks(Ac7 src) {
        if (src.elements.size() < 12) {
            throw new IllegalArgumentException(I18n.t(
                "Se necesita un ritmo AC7 de 12 elementos para intercambiar bloques.",
                "Need a 12-element AC7 rhythm to swap variation blocks."
            ));
        }
        Ac7 out = deepCopy(src);
        int[] lay = mixrLayout(out.mixr);
        int rowLen = MIXR_PARTS * 6;
        int[][] pairs = {{1, 7}, {2, 8}, {3, 9}, {4, 10}};
        for (int[] pair : pairs) {
            int ai = pair[0], bi = pair[1];
            Element ea = out.elements.get(ai), eb = out.elements.get(bi);
            ea.index = bi; eb.index = ai;
            out.elements.set(ai, eb);
            out.elements.set(bi, ea);
            if (lay != null) {
                int nEl = lay[1] / MIXR_PARTS;
                if (ai < nEl && bi < nEl) {
                    int oa = lay[0] + ai * rowLen, ob = lay[0] + bi * rowLen;
                    byte[] tmp = Arrays.copyOfRange(out.mixr, oa, oa + rowLen);
                    System.arraycopy(out.mixr, ob, out.mixr, oa, rowLen);
                    System.arraycopy(tmp, 0, out.mixr, ob, rowLen);
                }
            }
        }
        reindexStreams(out);
        return out;
    }

    public static Ac7 applyFade(Ac7 src, String target, String source, int repeats, int minVelPct) {
        if (!"intro".equals(target) && !"ending".equals(target) && !"both".equals(target)) {
            throw new IllegalArgumentException("Invalid fade target: " + target);
        }
        if (!"self".equals(source) && !"var1".equals(source) && !"var2".equals(source)) {
            throw new IllegalArgumentException("Invalid fade source: " + source);
        }
        Ac7 out = deepCopy(src);
        int[] meter = out.meter();
        int tpb = ticksPerBar(meter[0], meter[1]);
        int reps = Math.max(1, Math.min(4, repeats));
        double minRatio = Math.max(0.05, Math.min(0.80, minVelPct / 100.0));
        List<int[]> jobs = new ArrayList<>();
        if (("intro".equals(target) || "both".equals(target)) && out.elements.size() > 0) jobs.add(new int[]{0, 1});
        if (("ending".equals(target) || "both".equals(target)) && out.elements.size() > 5) jobs.add(new int[]{5, 0});

        int[] lay = mixrLayout(out.mixr);
        byte[] origMixr = Arrays.copyOf(out.mixr, out.mixr.length);
        int rowLen = MIXR_PARTS * 6;

        for (int[] job : jobs) {
            int dstIdx = job[0];
            boolean fadeIn = job[1] == 1;
            Element de;
            int unitTicks, totalTicks, effReps;
            if ("var1".equals(source) || "var2".equals(source)) {
                int srcIdx = "var1".equals(source) ? 1 : 2;
                if (srcIdx >= out.elements.size()) continue;
                Element se = out.elements.get(srcIdx);
                de = new Element(dstIdx, Arrays.copyOf(se.raw, se.raw.length), se.bars, new ArrayList<>(se.codes));
                for (Track t : se.tracks) de.tracks.add(cloneTrack(t));
                out.elements.set(dstIdx, de);
                if (lay != null) {
                    int nEl = lay[1] / MIXR_PARTS;
                    if (srcIdx < nEl && dstIdx < nEl) {
                        System.arraycopy(origMixr, lay[0] + srcIdx * rowLen, out.mixr, lay[0] + dstIdx * rowLen, rowLen);
                    }
                }
                unitTicks = Math.max(1, se.bars * tpb);
                int newBars = Math.min(16, Math.max(1, se.bars * reps));
                setBars(de, newBars);
                totalTicks = Math.max(1, newBars * tpb);
                effReps = reps;
            } else {
                de = out.elements.get(dstIdx);
                unitTicks = Math.max(1, de.bars * tpb);
                totalTicks = unitTicks;
                effReps = 1;
            }
            for (Track tr : de.tracks) {
                List<NoteEvent> baseNotes = tr.notes();
                List<CtrlEvent> baseCtrls = tr.inDrumSection() ? Collections.emptyList() : extractControllers(tr.frames);
                List<Frame> prefix = trackPrefix(tr);
                List<NoteEvent> faded = new ArrayList<>();
                List<CtrlEvent> repCtrls = new ArrayList<>();
                for (int r = 0; r < effReps; r++) {
                    int off = r * unitTicks;
                    for (NoteEvent n : baseNotes) {
                        int nt = n.tick + off;
                        if (nt >= totalTicks) continue;
                        double pos = Math.min(1.0, nt / (double) totalTicks);
                        double factor = fadeIn ? (minRatio + (1.0 - minRatio) * pos) : (1.0 - (1.0 - minRatio) * pos);
                        int nv = Math.max(8, Math.min(127, (int) Math.round(n.vel * factor)));
                        int nd = Math.max(1, Math.min(n.dur, totalTicks - nt));
                        faded.add(new NoteEvent(nt, nd, n.key, nv));
                    }
                    for (CtrlEvent c : baseCtrls) {
                        int nct = c.tick + off;
                        if (nct < totalTicks) repCtrls.add(new CtrlEvent(nct, c.code, c.val));
                    }
                }
                tr.frames = encodeTrack(faded, prefix, totalTicks, tr.inDrumSection(), repCtrls);
                tr.rawBytes = null;
            }
        }
        reindexStreams(out);
        return out;
    }

    public static TrackSettings getTrackSettings(Ac7 a, int partIndex) {
        if (partIndex < 2 || partIndex >= MIXR_PARTS) {
            throw new IllegalArgumentException("Track settings apply only to harmonic parts (Bass, Chord 1-5).");
        }
        Track found = null;
        int[] order = new int[a.elements.size()];
        int pos = 0;
        for (int idx : new int[]{1, 2, 0}) if (idx < a.elements.size()) order[pos++] = idx;
        for (int i = 0; i < a.elements.size(); i++) if (i != 0 && i != 1 && i != 2) order[pos++] = i;
        for (int ei : order) {
            for (Track t : a.elements.get(ei).tracks) {
                if (t.part() == partIndex && !t.inDrumSection()) { found = t; break; }
            }
            if (found != null) break;
        }
        if (found == null) {
            return new TrackSettings(partIndex == 2 ? 0 : 2, partIndex == 2 ? 4 : 7, 0, 0,
                partIndex == 2, partIndex == 2 ? 28 : 0, 0, false);
        }
        byte[] st = (found.starter != null && found.starter.length == 3) ? found.starter : new byte[]{0x02, 0x70, 0x00};
        int highLimit = 0;
        for (Frame f : found.frames) if (f.code == 0xE6) { highLimit = f.val; break; }
        return new TrackSettings(st[0] & 0xFF, (st[1] >> 4) & 0x0F, (st[1] >> 2) & 0x03, st[1] & 0x03,
            (st[2] & 0x80) != 0, st[2] & 0x7F, highLimit, true);
    }

    public static int editTrackSettings(Ac7 a, int partIndex, Integer chordTable, Integer breakpointPc,
                                        Integer inversion, Integer retrigger, Boolean fRoot,
                                        Integer lowLimit, Integer highLimit) {
        if (partIndex < 2 || partIndex >= MIXR_PARTS) {
            throw new IllegalArgumentException("Track settings apply only to harmonic parts (Bass, Chord 1-5).");
        }
        int modified = 0;
        for (Element el : a.elements) {
            for (Track t : el.tracks) {
                if (t.part() != partIndex || t.inDrumSection()) continue;
                byte[] st = (t.starter != null && t.starter.length == 3)
                    ? Arrays.copyOf(t.starter, 3) : new byte[]{0x02, 0x70, 0x00};
                int tbl = chordTable != null ? Math.max(0, Math.min(14, chordTable)) : (st[0] & 0xFF);
                int brk = breakpointPc != null ? (breakpointPc & 0x0F) : ((st[1] >> 4) & 0x0F);
                int inv = inversion != null ? Math.max(0, Math.min(2, inversion)) : ((st[1] >> 2) & 0x03);
                int ret = retrigger != null ? (retrigger & 0x03) : (st[1] & 0x03);
                int fr = fRoot != null ? (fRoot ? 1 : 0) : ((st[2] & 0x80) != 0 ? 1 : 0);
                int low = lowLimit != null ? Math.max(0, Math.min(127, lowLimit)) : (st[2] & 0x7F);
                t.starter = new byte[]{(byte) tbl, (byte) ((brk << 4) | (inv << 2) | ret), (byte) ((fr << 7) | low)};
                if (highLimit != null) {
                    int hl = Math.max(0, Math.min(127, highLimit));
                    List<Frame> frames = new ArrayList<>(t.frames);
                    if (hl == 0) {
                        frames.removeIf(f -> f.code == 0xE6);
                    } else {
                        boolean foundE6 = false;
                        for (int i = 0; i < frames.size(); i++) {
                            if (frames.get(i).code == 0xE6) {
                                frames.set(i, new Frame(frames.get(i).dt, 0xE6, hl));
                                foundE6 = true;
                                break;
                            }
                        }
                        if (!foundE6) {
                            int ins = 0;
                            while (ins < frames.size() && (frames.get(ins).code == 0xE5 || frames.get(ins).code == 0xB5) && frames.get(ins).dt == 0) {
                                ins++;
                            }
                            frames.add(ins, new Frame(0, 0xE6, hl));
                        }
                    }
                    t.frames = frames;
                }
                t.rawBytes = null;
                modified++;
            }
        }
        if (modified > 0 && hasSharedStreams(a)) reindexStreams(a);
        return modified;
    }

    public static int shiftOrMirrorPart(Ac7 a, int partIndex, int octaveShift, int mirrorOctave) {
        if (partIndex < 2 || partIndex >= MIXR_PARTS) {
            throw new IllegalArgumentException("Octave shift/mirror applies only to harmonic parts (Bass, Chord 1-5).");
        }
        if (octaveShift == 0 && mirrorOctave == 0) return 0;
        int[] meter = a.meter();
        int tpb = ticksPerBar(meter[0], meter[1]);
        int modified = 0;
        for (Element el : a.elements) {
            for (Track t : el.tracks) {
                if (t.part() != partIndex || t.inDrumSection()) continue;
                List<NoteEvent> notes = t.notes();
                if (notes.isEmpty()) continue;
                List<Frame> prefix = trackPrefix(t);
                List<CtrlEvent> ctrls = extractControllers(t.frames);
                int totalTicks = Math.max(el.bars * tpb, t.totalTicks());
                List<NoteEvent> out = new ArrayList<>();
                Set<Long> seen = new HashSet<>();
                for (NoteEvent n : notes) {
                    int nk = Math.max(12, Math.min(108, n.key + 12 * octaveShift));
                    long pk = (((long) n.tick) << 8) | nk;
                    if (seen.add(pk)) out.add(new NoteEvent(n.tick, n.dur, nk, n.vel));
                    if (mirrorOctave != 0) {
                        int mk = nk + 12 * mirrorOctave;
                        if (mk >= 12 && mk <= 108) {
                            long mkp = (((long) n.tick) << 8) | mk;
                            if (seen.add(mkp)) out.add(new NoteEvent(n.tick, n.dur, mk, n.vel));
                        }
                    }
                }
                t.frames = encodeTrack(out, prefix, totalTicks, false, ctrls);
                t.rawBytes = null;
                modified++;
            }
        }
        if (modified > 0 && hasSharedStreams(a)) reindexStreams(a);
        return modified;
    }

    public static Ac7 mergeElement(Ac7 dst, Ac7 src, int srcElIdx, int dstElIdx) {
        int[] dm = dst.meter(), sm = src.meter();
        if (dm[0] != sm[0] || dm[1] != sm[1]) {
            throw new IllegalArgumentException(I18n.f(
                "No se puede combinar: compases distintos (%d/%d vs %d/%d).",
                "Cannot merge: different time signatures (%d/%d vs %d/%d).",
                dm[0], dm[1], sm[0], sm[1]
            ));
        }
        if (srcElIdx < 0 || srcElIdx >= src.elements.size() || dstElIdx < 0 || dstElIdx >= dst.elements.size()) {
            throw new IllegalArgumentException("Element index out of range.");
        }
        Ac7 out = deepCopy(dst);
        Element se = src.elements.get(srcElIdx);
        Element ne = new Element(dstElIdx, Arrays.copyOf(se.raw, se.raw.length), se.bars, new ArrayList<>(se.codes));
        for (Track t : se.tracks) ne.tracks.add(cloneTrack(t));
        out.elements.set(dstElIdx, ne);
        int[] dLay = mixrLayout(out.mixr);
        int[] sLay = mixrLayout(src.mixr);
        int rowLen = MIXR_PARTS * 6;
        if (dLay != null && sLay != null && dstElIdx < dLay[1] / MIXR_PARTS && srcElIdx < sLay[1] / MIXR_PARTS) {
            System.arraycopy(src.mixr, sLay[0] + srcElIdx * rowLen, out.mixr, dLay[0] + dstElIdx * rowLen, rowLen);
        }
        reindexStreams(out);
        return out;
    }

    public static AuditReport audit(Ac7 a, CtxCatalog cat, String targetModel) {
        AuditReport rep = new AuditReport();
        for (int[] tv : readTlvBounds(a.fileParams, 0, a.fileParams.length)) {
            if (tv[0] == 0x46 || tv[0] == 0x48) { rep.hasHeaderDsp = true; break; }
        }
        for (Element el : a.elements) {
            int o = 6;
            boolean seenFe = false;
            while (o + 1 < el.raw.length) {
                int pid = el.raw[o] & 0xFF;
                if (pid == META) break;
                int ln = el.raw[o + 1] & 0xFF;
                if (pid == 0xFE) seenFe = true;
                else if (pid == 0x36) rep.hasEqFilters = true;
                else if (seenFe && (pid == 0x31 || pid == 0x32 || pid == 0x33)) rep.hasDrumOverrides = true;
                o += 2 + ln;
            }
        }
        int[] lay = mixrLayout(a.mixr);
        int activeN = CtxCatalog.MODEL_700_800.equals(targetModel) ? Math.min(6, a.elements.size()) : a.elements.size();
        if (cat != null && lay != null) {
            int nEl = Math.min(activeN, lay[1] / MIXR_PARTS);
            for (int p = 0; p < MIXR_PARTS; p++) {
                String role = PART_ROLES[p];
                Set<Integer> dspPairs = new HashSet<>();
                for (int e = 0; e < nEl; e++) {
                    int[] r = mixerRow(a, e, p);
                    if (r == null) continue;
                    if (cat.isDspTone(r[1], r[0])) dspPairs.add((r[1] << 8) | r[0]);
                }
                if (!dspPairs.isEmpty()) rep.dspToneParts.add(role);
                if (dspPairs.size() >= 2) {
                    rep.dspDropoutParts.add(role);
                    rep.warnings.add(I18n.f(
                        "Riesgo de corte DSP en %s: cambia entre tonos DSP distintos en sus variaciones.",
                        "DSP drop-out risk on %s: switches between different DSP tones across variations.", role
                    ));
                }
            }
            if (rep.dspToneParts.size() > 2) {
                rep.warnings.add(I18n.f(
                    "Usa %d tonos DSP entre partes (límite CT-X: 2 DSP simultáneos).",
                    "Uses %d DSP tones across parts (CT-X limit: 2 simultaneous DSPs).", rep.dspToneParts.size()
                ));
            }
            int elCheck = Math.min(1, a.elements.size() - 1);
            for (int p = 0; p < MIXR_PARTS; p++) {
                int[] r = mixerRow(a, elCheck, p);
                if (r == null) continue;
                if (Math.abs(r[3] - 64) >= 16 && cat.isForcedStereo(r[1], r[0], false)) {
                    String role = PART_ROLES[p];
                    rep.forcedStereoPannedParts.add(role);
                    rep.warnings.add(I18n.f(
                        "Tono estéreo forzado paneado fuera del centro: %s (pan=%d).",
                        "Forced stereo tone panned off-center: %s (pan=%d).", role, r[3]
                    ));
                }
            }
        }
        return rep;
    }

    public static String describe(Ac7 a, CtxCatalog cat, String targetModel) {
        int[] m = a.meter();
        StringBuilder sb = new StringBuilder();
        sb.append(I18n.f("Nombre: %s | Tempo: %d BPM | Compás: %d/%d | Elementos: %d",
            "Name: %s | Tempo: %d BPM | Meter: %d/%d | Elements: %d",
            a.name(), a.tempo(), m[0], m[1], a.elements.size())).append('\n');
        int el = Math.min(1, a.elements.size() - 1);
        for (int p = 0; p < 8; p++) {
            int[] row = mixerRow(a, el, p);
            if (row == null) continue;
            Catalog.Instrument inst = cat.lookup(targetModel, row[1], row[0]);
            String tname = inst != null ? inst.name : ("B" + row[1] + ":P" + row[0]);
            sb.append(String.format(Locale.ROOT, "  %-6s %s (B%d:P%d) vol=%d pan=%d rev=%d cho=%d\n",
                PART_ROLES[p], tname, row[1], row[0], row[2], row[3], row[4], row[5]));
        }
        AuditReport rep = audit(a, cat, targetModel);
        List<String> flags = new ArrayList<>();
        if (rep.hasHeaderDsp) flags.add("DSP");
        if (rep.hasEqFilters) flags.add("EQ");
        if (rep.hasDrumOverrides) flags.add(I18n.t("Sust. bat.", "Drum ovr."));
        if (!flags.isEmpty()) {
            sb.append(I18n.t("Marcadores: ", "Flags: ")).append(String.join(", ", flags)).append('\n');
        }
        for (String w : rep.warnings) sb.append("⚠ ").append(w).append('\n');
        return sb.toString();
    }
}
