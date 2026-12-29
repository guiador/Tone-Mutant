package org.tonemutant.android;

import java.util.*;

/** Pure-Java Yamaha .STY/.PRS/.BCS/.PCS to Casio CT-X .AC7 converter matching desktop behavior. */
public final class StyConverter {
    public static final String[] VARIATION_MODES = {"v1_v2", "v3_v4", "v1_v4", "split", "all_4var"};
    public static final String[] CHORD_FIX_CHOICES = {"casm-7th", "maj7-to-maj", "maj7-drop", "none"};
    public static final String[] DRUM_MAP_CHOICES = {
        "auto-kit",
        "yamaha-xg-ctx",
        "yamaha-brush-ctx",
        "yamaha-elec-dance-ctx",
        "yamaha-orch-ctx",
        "yamaha-latin-perc-ctx",
        "twokit-std-latin",
        "identity"
    };
    public static final String[] DRUM_QUANTIZE_CHOICES = {"none", "1/16", "1/32"};
    public static final String[] EFFECT_PROFILE_CHOICES = {"auto", "none", "ballad", "latin", "rock", "dance", "jazz", "pop"};
    private static final Set<Integer> LATIN_PERC_KEYS = new HashSet<>(Arrays.asList(
        54, 56, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 73, 74, 75, 76, 77, 82
    ));

    private static final Map<String, String> ELEMENT_MAP;
    static {
        Map<String, String> m = new HashMap<>();
        m.put("Intro A", "Intro1"); m.put("Intro B", "Intro2"); m.put("Intro C", "Intro3"); m.put("Intro D", "Intro4");
        m.put("Main A", "Variation1"); m.put("Main B", "Variation2"); m.put("Main C", "Variation3"); m.put("Main D", "Variation4");
        m.put("Fill In AA", "Fill1"); m.put("Fill In BA", "Fill1");
        m.put("Fill In BB", "Fill2"); m.put("Fill In AB", "Fill2");
        m.put("Fill In CC", "Fill3"); m.put("Fill In DD", "Fill4");
        m.put("Ending A", "Ending1"); m.put("Ending B", "Ending2"); m.put("Ending C", "Ending3"); m.put("Ending D", "Ending4");
        ELEMENT_MAP = Collections.unmodifiableMap(m);
    }

    private static final String[] PRIORITY_ELEMENTS = {"Variation1", "Variation2", "Fill1", "Fill2", "Intro1", "Ending1"};
    private static final String[] CHORD_SLOTS = {"chord4", "chord3", "chord2", "chord1"};

    public static final class Options {
        public String targetModel = CtxCatalog.MODEL_700_800;
        public String rhythmName = "";
        public String variationMode = "v1_v2";
        public String chordFix = "casm-7th";
        public String drumMapName = "auto-kit";
        public int drumDedupeWindow = 4;
        public String drumQuantize = "none";
        public int transpose = 0;
        public boolean useCommunityRemap = true;
        public boolean preserveControllers = true;
        public String effectProfile = "auto";
        public boolean enforceDspBudget = true;
        public byte[] templateAc7 = null;
    }

    public static final class Result {
        public final List<byte[]> outputs = new ArrayList<>();
        public final List<String> filenames = new ArrayList<>();
        public final List<String> log = new ArrayList<>();
        public final List<String> warnings = new ArrayList<>();
        public Ac7Codec.Ac7 primaryAc7;
        public String logText() {
            StringBuilder sb = new StringBuilder();
            for (String l : log) sb.append(l).append('\n');
            for (String w : warnings) sb.append("WARN: ").append(w).append('\n');
            return sb.toString();
        }
    }

    private static final class Note {
        int tick, dur, key, vel;
        Note(int t, int d, int k, int v) { tick = t; dur = d; key = k; vel = v; }
    }

    private static final class Part {
        String role;
        int tone = 0, msb = 0, lsb = 0, volume = 100, pan = 64, reverb = 40, chorus = 0;
        boolean volumeExplicit = false, panExplicit = false;
        int casioProg = -1, casioBank = -1;
        String casioName = "";
        List<Note> notes = new ArrayList<>();
        List<Ac7Codec.CtrlEvent> ctrls = new ArrayList<>();
        Integer casmSourceChord, casmNtr, casmNtt, casmHighKey, casmRetrigger;
        Integer casioTable, casioBreak, casioInv, casioRetrig, casioFroot;
        Part(String role) { this.role = role; }
        boolean isDrum() { return "drum".equals(role) || "perc".equals(role); }
        Part copy() {
            Part c = new Part(role);
            c.tone = tone; c.msb = msb; c.lsb = lsb; c.volume = volume; c.pan = pan;
            c.volumeExplicit = volumeExplicit; c.panExplicit = panExplicit;
            c.reverb = reverb; c.chorus = chorus;
            c.casioProg = casioProg; c.casioBank = casioBank; c.casioName = casioName;
            for (Note n : notes) c.notes.add(new Note(n.tick, n.dur, n.key, n.vel));
            c.ctrls.addAll(ctrls);
            c.casmSourceChord = casmSourceChord; c.casmNtr = casmNtr; c.casmNtt = casmNtt;
            c.casmHighKey = casmHighKey; c.casmRetrigger = casmRetrigger;
            return c;
        }
    }

    private static final class IrEl {
        String name;
        int bars;
        Map<String, Part> parts = new LinkedHashMap<>();
        IrEl(String name, int bars) { this.name = name; this.bars = bars; }
        IrEl copyAs(String newName) {
            IrEl c = new IrEl(newName, bars);
            for (Map.Entry<String, Part> e : parts.entrySet()) c.parts.put(e.getKey(), e.getValue().copy());
            return c;
        }
    }

    private static final class Rhythm {
        double tempoBpm;
        int num, den, ppqn = 96;
        Map<String, IrEl> elements = new LinkedHashMap<>();
        List<String> casmNotes = new ArrayList<>();
    }

    private static Map<Integer, List<Note>> pairNotes(List<SmfYamaha.Ev> events) {
        Map<Integer, List<Note>> out = new HashMap<>();
        Map<Long, Deque<int[]>> open = new HashMap<>();
        for (SmfYamaha.Ev e : events) {
            if ("note_on".equals(e.kind)) {
                long k = (((long) e.ch) << 8) | (e.a & 0xFF);
                open.computeIfAbsent(k, x -> new ArrayDeque<>()).addLast(new int[]{e.tick, e.b});
            } else if ("note_off".equals(e.kind)) {
                long k = (((long) e.ch) << 8) | (e.a & 0xFF);
                Deque<int[]> q = open.get(k);
                if (q != null && !q.isEmpty()) {
                    int[] s = q.removeFirst();
                    out.computeIfAbsent(e.ch, x -> new ArrayList<>())
                        .add(new Note(s[0], Math.max(1, e.tick - s[0]), e.a, s[1]));
                }
            }
        }
        for (Map.Entry<Long, Deque<int[]>> en : open.entrySet()) {
            int ch = (int) (en.getKey() >> 8), key = (int) (en.getKey() & 0xFF);
            for (int[] s : en.getValue()) {
                out.computeIfAbsent(ch, x -> new ArrayList<>()).add(new Note(s[0], 24, key, s[1]));
            }
        }
        for (List<Note> ls : out.values()) ls.sort(Comparator.comparingInt((Note n) -> n.tick).thenComparingInt(n -> n.key));
        return out;
    }

    private static Map<Integer, Map<String, Integer>> mixerAt(SmfYamaha.Style st, int before) {
        Map<Integer, Map<String, Integer>> m = new HashMap<>();
        for (SmfYamaha.Ev e : st.events) {
            if (e.tick >= before) break;
            if ("pc".equals(e.kind)) {
                m.computeIfAbsent(e.ch, k -> new HashMap<>()).put("tone", e.a);
            } else if ("cc".equals(e.kind)) {
                String fld = e.a == 0 ? "msb" : e.a == 32 ? "lsb" : e.a == 7 ? "volume" : e.a == 10 ? "pan" : e.a == 91 ? "reverb" : e.a == 93 ? "chorus" : null;
                if (fld != null) m.computeIfAbsent(e.ch, k -> new HashMap<>()).put(fld, e.b);
            }
        }
        return m;
    }

    private static int[] ctabRank(SmfYamaha.Ctab ct, int destCh, int nNotes) {
        return new int[]{
            ct.noteMute() == 0x0FFF ? 1 : 0,
            Integer.bitCount(ct.noteMute()),
            ct.sourceRoot() == 0 ? 1 : 0,
            ct.srcChannel == destCh ? 1 : 0,
            nNotes
        };
    }

    private static int compareRank(int[] a, int[] b) {
        for (int i = 0; i < a.length; i++) if (a[i] != b[i]) return Integer.compare(b[i], a[i]);
        return 0;
    }

    private static Rhythm fromStyle(SmfYamaha.Style st) {
        Rhythm r = new Rhythm();
        r.tempoBpm = st.tempoBpm; r.num = st.numerator; r.den = st.denominator;
        double scale = 96.0 / Math.max(1, st.division);
        int tpb = st.ticksPerBar();
        Map<Integer, List<Note>> notesByCh = pairNotes(st.events);
        Map<Integer, List<SmfYamaha.Ev>> ctrlByCh = new HashMap<>();
        for (SmfYamaha.Ev e : st.events) {
            if (("cc".equals(e.kind) && (e.a == 1 || e.a == 11 || e.a == 71 || e.a == 74)) || "pb".equals(e.kind)) {
                ctrlByCh.computeIfAbsent(e.ch, k -> new ArrayList<>()).add(e);
            }
        }
        Map<String, List<SmfYamaha.Ctab>> ctabsIdx = new HashMap<>();
        for (SmfYamaha.Ctab ct : st.ctabs) {
            ctabsIdx.computeIfAbsent(ct.section + "|" + ct.destChannel(), k -> new ArrayList<>()).add(ct);
        }

        for (SmfYamaha.Section sec : st.musicalSections()) {
            String elName = ELEMENT_MAP.get(sec.name);
            if (elName == null) continue;
            int bars = Math.max(1, (int) Math.round((sec.end - sec.start) / (double) tpb));
            int limit = sec.start + bars * tpb;
            Map<Integer, Map<String, Integer>> mix = mixerAt(st, sec.end);
            IrEl el = new IrEl(elName, bars);

            // First pass: resolve CASM routing to avoid duplicate source channel reuse
            Map<Integer, SmfYamaha.Ctab> chosenMap = new HashMap<>();
            Map<Integer, List<Note>> chosenNotes = new HashMap<>();
            Set<Integer> claimedByCasm = new HashSet<>();
            for (int destCh : SmfYamaha.YAMAHA_DEST_CHANNELS) {
                List<SmfYamaha.Ctab> cands = ctabsIdx.get(sec.name + "|" + destCh);
                if (cands == null || cands.isEmpty()) cands = ctabsIdx.get("?|" + destCh);
                if (cands == null) continue;
                SmfYamaha.Ctab bestCt = null;
                List<Note> bestNs = null;
                int[] bestRank = null;
                for (SmfYamaha.Ctab ct : cands) {
                    List<Note> ns = sliceNotes(notesByCh.get(ct.srcChannel), sec.start, limit);
                    if (ns.isEmpty()) continue;
                    int[] rk = ctabRank(ct, destCh, ns.size());
                    if (bestRank == null || compareRank(rk, bestRank) < 0) {
                        bestRank = rk; bestCt = ct; bestNs = ns;
                    }
                }
                if (bestCt != null) {
                    chosenMap.put(destCh, bestCt);
                    chosenNotes.put(destCh, bestNs);
                    claimedByCasm.add(bestCt.srcChannel);
                }
            }

            for (int destCh : SmfYamaha.YAMAHA_DEST_CHANNELS) {
                String role = SmfYamaha.YAMAHA_CHANNEL_PART.get(destCh);
                SmfYamaha.Ctab chosen = chosenMap.get(destCh);
                int srcCh = destCh, rootShift = 0;
                List<Note> src;
                if (chosen != null) {
                    src = chosenNotes.get(destCh);
                    srcCh = chosen.srcChannel;
                    if (destCh >= 10 && chosen.ntr() == 0 && chosen.sourceRoot() >= 1 && chosen.sourceRoot() <= 11) {
                        int rv = chosen.sourceRoot();
                        rootShift = rv <= 6 ? -rv : (12 - rv);
                    }
                } else if (claimedByCasm.contains(destCh)) {
                    src = Collections.emptyList();
                } else {
                    src = sliceNotes(notesByCh.get(destCh), sec.start, limit);
                }
                if (src.isEmpty()) continue;

                Part p = new Part(role);
                Map<String, Integer> cfg = mix.getOrDefault(srcCh, mix.getOrDefault(destCh, Collections.emptyMap()));
                if (cfg.containsKey("tone")) p.tone = cfg.get("tone");
                if (cfg.containsKey("msb")) p.msb = cfg.get("msb");
                if (cfg.containsKey("lsb")) p.lsb = cfg.get("lsb");
                if (cfg.containsKey("volume")) { p.volume = cfg.get("volume"); p.volumeExplicit = true; }
                if (cfg.containsKey("pan")) { p.pan = cfg.get("pan"); p.panExplicit = true; }
                if (cfg.containsKey("reverb")) p.reverb = cfg.get("reverb");
                if (cfg.containsKey("chorus")) p.chorus = cfg.get("chorus");
                for (Note n : src) {
                    int t = (int) Math.round((n.tick - sec.start) * scale);
                    int d = Math.max(1, (int) Math.round(Math.min(n.dur, limit - n.tick) * scale));
                    int k = Math.max(0, Math.min(127, n.key + rootShift));
                    p.notes.add(new Note(t, d, k, n.vel));
                }
                if (chosen != null && "Ctab".equals(chosen.kind)) {
                    p.casmSourceChord = chosen.sourceChord();
                    p.casmNtr = chosen.ntr();
                    p.casmNtt = chosen.ntt();
                    p.casmHighKey = chosen.highKey();
                    p.casmRetrigger = chosen.retrigger();
                }
                if (!p.isDrum()) {
                    Map<Integer, Integer> lastByCode = new HashMap<>();
                    for (SmfYamaha.Ev e : ctrlByCh.getOrDefault(srcCh, Collections.emptyList())) {
                        if (e.tick < sec.start || e.tick >= limit) continue;
                        int t = (int) Math.round((e.tick - sec.start) * scale);
                        int code, val;
                        if ("cc".equals(e.kind)) {
                            code = e.a == 1 ? 0xB0 : e.a == 11 ? 0xB5 : e.a == 74 ? 0xBA : 0xBB;
                            val = e.b & 0x7F;
                        } else {
                            code = 0x8E;
                            int v = Math.max(-128, Math.min(127, (int) ((e.b * 128 + e.a - 8192) / 64.0)));
                            val = v < 0 ? ((256 + v) & 0xFF) : (v & 0xFF);
                        }
                        if (Integer.valueOf(val).equals(lastByCode.get(code))) continue;
                        if (!p.ctrls.isEmpty() && p.ctrls.get(p.ctrls.size() - 1).tick == t && p.ctrls.get(p.ctrls.size() - 1).code == code) {
                            p.ctrls.set(p.ctrls.size() - 1, new Ac7Codec.CtrlEvent(t, code, val));
                        } else {
                            p.ctrls.add(new Ac7Codec.CtrlEvent(t, code, val));
                        }
                        lastByCode.put(code, val);
                    }
                }
                if (srcCh != destCh || rootShift != 0) {
                    r.casmNotes.add(String.format(Locale.ROOT, "CASM %s/%s: ch %d -> ch %d, root %+d", elName, role, srcCh + 1, destCh + 1, rootShift));
                }
                el.parts.put(role, p);
            }
            if (!el.parts.isEmpty()) r.elements.put(elName, el);
        }
        return r;
    }

    private static List<Note> sliceNotes(List<Note> ls, int start, int limit) {
        if (ls == null || ls.isEmpty()) return Collections.emptyList();
        List<Note> out = new ArrayList<>();
        for (Note n : ls) if (n.tick >= start && n.tick < limit) out.add(n);
        return out;
    }

    private static void promoteMissingCore(Rhythm r, List<String> log) {
        if (!r.elements.containsKey("Intro1")) {
            for (String d : new String[]{"Intro2", "Intro3", "Intro4"}) {
                if (r.elements.containsKey(d)) {
                    r.elements.put("Intro1", r.elements.get(d).copyAs("Intro1"));
                    log.add("Promoted " + d + " -> Intro1");
                    break;
                }
            }
        }
        if (!r.elements.containsKey("Ending1")) {
            for (String d : new String[]{"Ending2", "Ending3", "Ending4"}) {
                if (r.elements.containsKey(d)) {
                    r.elements.put("Ending1", r.elements.get(d).copyAs("Ending1"));
                    log.add("Promoted " + d + " -> Ending1");
                    break;
                }
            }
        }
        if (!r.elements.containsKey("Variation2") && r.elements.containsKey("Variation1")) {
            r.elements.put("Variation2", r.elements.get("Variation1").copyAs("Variation2"));
            log.add("Duplicated Variation1 -> Variation2");
        }
        if (!r.elements.containsKey("Fill2") && r.elements.containsKey("Fill1")) {
            r.elements.put("Fill2", r.elements.get("Fill1").copyAs("Fill2"));
            log.add("Duplicated Fill1 -> Fill2");
        }
    }

    private static void clampElements(Rhythm r, List<String> warnings) {
        int tpb = Ac7Codec.ticksPerBar(r.num, r.den);
        for (IrEl el : r.elements.values()) {
            int maxBars = el.name.startsWith("Fill") ? 2 : 16;
            int want = Math.max(1, Math.min(maxBars, el.bars));
            if (want != el.bars) {
                warnings.add("Clamped " + el.name + ": " + el.bars + " -> " + want + " bars.");
                el.bars = want;
                for (Part p : el.parts.values()) p.notes.removeIf(n -> n.tick >= want * tpb);
            }
        }
    }

    private static List<Note> dedupe(List<Note> notes, int window) {
        notes.sort(Comparator.comparingInt((Note n) -> n.tick).thenComparingInt(n -> n.key).thenComparingInt(n -> -n.vel));
        List<Note> out = new ArrayList<>();
        Map<Integer, Integer> last = new HashMap<>();
        for (Note n : notes) {
            Integer prev = last.get(n.key);
            if (prev != null && n.tick - out.get(prev).tick <= window) {
                if (n.vel > out.get(prev).vel) out.set(prev, n);
                continue;
            }
            last.put(n.key, out.size());
            out.add(n);
        }
        return out;
    }

    private static int[] remapDrums(Rhythm r, CtxCatalog.DrumMap dmap, int window) {
        int dropped = 0, merged = 0, moved = 0;
        for (IrEl el : r.elements.values()) {
            Map<String, List<Note>> incoming = new HashMap<>();
            for (Map.Entry<String, Part> en : el.parts.entrySet()) {
                Part p = en.getValue();
                if (!p.isDrum()) continue;
                List<Note> kept = new ArrayList<>();
                for (Note n : p.notes) {
                    Object dst = dmap.apply(n.key, p.role);
                    if (dst == null) dropped++;
                    else if (dst instanceof CtxCatalog.MoveTarget) {
                        CtxCatalog.MoveTarget mv = (CtxCatalog.MoveTarget) dst;
                        n.key = mv.key;
                        if (mv.part.equals(p.role)) kept.add(n);
                        else if (el.parts.containsKey(mv.part) && el.parts.get(mv.part).isDrum()) {
                            incoming.computeIfAbsent(mv.part, k -> new ArrayList<>()).add(n);
                            moved++;
                        } else kept.add(n);
                    } else {
                        n.key = (Integer) dst;
                        kept.add(n);
                    }
                }
                p.notes = kept;
            }
            for (Map.Entry<String, List<Note>> en : incoming.entrySet()) {
                el.parts.get(en.getKey()).notes.addAll(en.getValue());
            }
            for (Part p : el.parts.values()) {
                if (!p.isDrum()) continue;
                int before = p.notes.size();
                p.notes = dedupe(p.notes, window);
                merged += Math.max(0, before - p.notes.size());
            }
        }
        return new int[]{dropped, merged, moved};
    }

    private static int quantizeDrums(Rhythm r, String grid) {
        if (grid == null || "none".equals(grid)) return 0;
        int step = "1/16".equals(grid) ? Math.max(1, r.ppqn / 4) : "1/32".equals(grid) ? Math.max(1, r.ppqn / 8) : 0;
        if (step <= 0) return 0;
        int tpb = Ac7Codec.ticksPerBar(r.num, r.den), shifted = 0;
        for (IrEl el : r.elements.values()) {
            int limit = Math.max(1, el.bars * tpb);
            for (Part p : el.parts.values()) {
                if (!p.isDrum()) continue;
                for (Note n : p.notes) {
                    int snap = Math.max(0, Math.min(limit - 1, Math.round(n.tick / (float) step) * step));
                    if (snap != n.tick) { n.tick = snap; shifted++; }
                }
                p.notes = dedupe(p.notes, 0);
            }
        }
        return shifted;
    }

    private static int casmTableId(int sourceChord, int ntt, String chordFix) {
        if (sourceChord == 0) {
            if (ntt == 1) return 8; if (ntt == 2) return 2; if (ntt == 3) return 0; if (ntt == 4) return 11; if (ntt == 5) return 13;
        } else if (sourceChord == 8) {
            if (ntt == 1) return 9; if (ntt == 2) return 7; if (ntt == 3) return 9; if (ntt == 4) return 11; if (ntt == 5) return 13;
        } else if (sourceChord == 19) {
            if (ntt == 1 || ntt == 2) return 6; if (ntt == 3) return 1; if (ntt == 4) return 11; if (ntt == 5) return 13;
        } else if (sourceChord == 14) {
            if (ntt == 1 || ntt == 2) return 6; if (ntt == 3) return 1; if (ntt == 4) return 11; if (ntt == 5) return 13;
        } else if (sourceChord == 2) {
            if ("casm-7th".equals(chordFix)) {
                if (ntt == 1) return 8; if (ntt == 2) return 6; if (ntt == 3) return 1; if (ntt == 4) return 11; if (ntt == 5) return 13;
            } else {
                if (ntt == 1) return 8; if (ntt == 2) return 2; if (ntt == 3) return 0; if (ntt == 4) return 11; if (ntt == 5) return 13;
            }
        }
        return ntt == 3 ? 0 : (ntt == 1 ? 8 : 2);
    }

    private static int applyCasmChordParams(Rhythm r, String chordFix) {
        int changed = 0;
        for (IrEl el : r.elements.values()) {
            for (Part p : el.parts.values()) {
                if (p.isDrum()) continue;
                if (p.casmHighKey != null) p.casioBreak = (p.casmHighKey + 1) % 12;
                if (p.casmNtr != null) p.casioInv = p.casmNtr == 1 ? 1 : 0;
                if (p.casmRetrigger != null) {
                    if (p.casmRetrigger == 0) { p.casioRetrig = 1; p.casioFroot = 0; }
                    else if (p.casmRetrigger == 2 || p.casmRetrigger == 4) { p.casioRetrig = 0; p.casioFroot = 1; }
                    else { p.casioRetrig = 0; p.casioFroot = 0; }
                }
                if (p.casmSourceChord == null || p.casmNtt == null) continue;
                int sc = p.casmSourceChord, ntt = p.casmNtt;
                p.casioTable = casmTableId(sc, ntt, chordFix);
                if (!"casm-7th".equals(chordFix)) continue;
                if (sc == 14 && (ntt == 1 || ntt == 2 || ntt == 3)) {
                    for (Note n : p.notes) {
                        int pc = n.key % 12;
                        int sh = pc == 3 ? 1 : (pc == 5 ? 2 : 0);
                        if (sh != 0) { n.key = Math.max(0, Math.min(127, n.key + sh)); changed++; }
                    }
                } else if (sc == 2 && (ntt == 2 || ntt == 3)) {
                    for (Note n : p.notes) {
                        if (n.key % 12 == 11) { n.key = Math.max(0, n.key - 1); changed++; }
                    }
                }
            }
        }
        return changed;
    }

    private static int applyChordFix(Rhythm r, String mode) {
        if (!"maj7-to-maj".equals(mode) && !"maj7-drop".equals(mode)) return 0;
        int changed = 0;
        for (IrEl el : r.elements.values()) {
            for (Part p : el.parts.values()) {
                if (p.isDrum() || "bass".equals(p.role)) continue;
                List<Note> kept = new ArrayList<>();
                for (Note n : p.notes) {
                    if (n.key % 12 == 11) {
                        changed++;
                        if ("maj7-to-maj".equals(mode)) { n.key = Math.min(127, n.key + 1); kept.add(n); }
                    } else kept.add(n);
                }
                p.notes = kept;
            }
        }
        return changed;
    }

    private static int clampOctaves(Rhythm r) {
        int folded = 0;
        for (IrEl el : r.elements.values()) {
            for (Part p : el.parts.values()) {
                if (p.isDrum()) continue;
                int lo = "bass".equals(p.role) ? 28 : 36;
                int hi = "bass".equals(p.role) ? 60 : 84;
                for (Note n : p.notes) {
                    int orig = n.key;
                    while (n.key > hi) n.key -= 12;
                    while (n.key < lo) n.key += 12;
                    if (n.key != orig) folded++;
                }
            }
        }
        return folded;
    }

    public static Result convert(byte[] styBytes, String sourceName, CtxCatalog cat, Options opt) {
        Result res = new Result();
        SmfYamaha.Style st = SmfYamaha.parse(styBytes, sourceName);
        Rhythm r = fromStyle(st);
        res.log.add(String.format(Locale.ROOT, "Loaded %s (%s, %.1f BPM, %d/%d)", sourceName, st.sffVersion.isEmpty() ? "SFF?" : st.sffVersion, st.tempoBpm, st.numerator, st.denominator));
        res.log.addAll(r.casmNotes);
        promoteMissingCore(r, res.log);
        clampElements(r, res.warnings);

        Ac7Codec.Ac7 ac7;
        if (opt.templateAc7 != null && opt.templateAc7.length > 0) {
            ac7 = Ac7Codec.parse(opt.templateAc7);
            if (ac7.elements.size() < 6) throw new IllegalArgumentException("Template AC7 must have at least 6 elements");
        } else {
            if ("all_4var".equals(opt.variationMode) || "split".equals(opt.variationMode)) {
                throw new IllegalArgumentException("Variation mode '" + opt.variationMode + "' requires a 12-element template AC7");
            }
            Map<String, Integer> bars = new HashMap<>();
            for (Map.Entry<String, IrEl> e : r.elements.entrySet()) bars.put(e.getKey(), e.getValue().bars);
            ac7 = Ac7Codec.buildScratchAc7("RHYTHM", st.tempoBpm, st.numerator, st.denominator, bars);
            res.log.add("Built 6-element / 8-part AC7 from scratch.");
        }

        // Fold missing roles into free chord slots
        for (Ac7Codec.Element ae : ac7.elements) {
            IrEl ie = r.elements.get(ae.role());
            if (ie == null) continue;
            Set<String> avail = new HashSet<>();
            for (Ac7Codec.Track tr : ae.tracks) avail.add(tr.role());
            for (String role : new ArrayList<>(ie.parts.keySet())) {
                if (avail.contains(role)) continue;
                Part p = ie.parts.get(role);
                if (p.notes.isEmpty()) { ie.parts.remove(role); continue; }
                for (String slot : CHORD_SLOTS) {
                    if (avail.contains(slot) && !ie.parts.containsKey(slot)) {
                        p.role = slot; ie.parts.put(slot, p); ie.parts.remove(role);
                        res.log.add("Folded " + ie.name + " " + role + " -> " + slot);
                        break;
                    }
                }
            }
        }

        Map<String, Integer> autoKits = null;
        CtxCatalog.DrumMap dmap = null;
        if ("auto-kit".equals(opt.drumMapName)) {
            autoKits = applyAutoKitDrums(r, cat, opt.targetModel, Math.max(0, opt.drumDedupeWindow), res.log);
        } else {
            dmap = cat.getDrumMap(opt.drumMapName);
            int[] dr = remapDrums(r, dmap, Math.max(0, opt.drumDedupeWindow));
            res.log.add(String.format(Locale.ROOT, "Drum map '%s' (dedupe=%dt): dropped=%d, merged=%d, moved=%d",
                dmap.name, opt.drumDedupeWindow, dr[0], dr[1], dr[2]));
        }
        if (opt.drumQuantize != null && !"none".equals(opt.drumQuantize)) {
            int q = quantizeDrums(r, opt.drumQuantize);
            res.log.add("Quantized drums to " + opt.drumQuantize + ": shifted " + q + " hit(s).");
        }

        int cs = applyCasmChordParams(r, opt.chordFix);
        if (cs > 0) res.log.add("CASM chord params ('" + opt.chordFix + "'): adjusted " + cs + " note(s).");
        int cf = applyChordFix(r, opt.chordFix);
        if (cf > 0) res.log.add("Chord fix '" + opt.chordFix + "': adjusted " + cf + " note(s).");
        if (opt.transpose != 0) {
            for (IrEl el : r.elements.values()) for (Part p : el.parts.values()) if (!p.isDrum()) for (Note n : p.notes) n.key = Math.max(0, Math.min(127, n.key + opt.transpose));
            res.log.add("Transposed melodic parts by " + opt.transpose + " semitone(s).");
        }
        int oct = clampOctaves(r);
        if (oct > 0) res.log.add("Normalized melodic octaves: folded " + oct + " note(s).");

        // Map melodic tones + optional AC7Editor remap.txt + PSR/XG voice table + drum kits
        Map<String, Integer> explicitKits = autoKits != null ? autoKits : (dmap != null ? dmap.partKits : Collections.emptyMap());
        int psrHits = 0;
        for (IrEl el : r.elements.values()) {
            for (Part p : el.parts.values()) {
                if (p.isDrum()) {
                    if (autoKits != null && p.casioBank >= 0 && p.casioProg >= 0) continue;
                    CtxCatalog.ToneMapping km = explicitKits.containsKey(p.role)
                        ? cat.mapToneToModel(CtxCatalog.DRUM_BANK, explicitKits.get(p.role), opt.targetModel)
                        : cat.mapYamahaDrumKit(p.msb, p.lsb, p.tone, opt.targetModel);
                    p.casioBank = km.dstBank; p.casioProg = km.dstProgram; p.casioName = km.dstName;
                } else {
                    CtxCatalog.ToneMapping tm = cat.mapToneToModel(0, p.tone, opt.targetModel);
                    p.casioBank = tm.dstBank; p.casioProg = tm.dstProgram; p.casioName = tm.dstName;
                    boolean hitRemap = false;
                    if (opt.useCommunityRemap) {
                        CtxCatalog.RemapEntry re = cat.lookupCommunityRemap(p.msb, p.lsb, p.tone);
                        if (re != null) {
                            hitRemap = true;
                            CtxCatalog.ToneMapping cm = cat.mapToneToModel(re.dstBank, re.dstProg, opt.targetModel);
                            p.casioBank = cm.dstBank; p.casioProg = cm.dstProgram; p.casioName = cm.dstName;
                            if (re.megaVoice && re.maxVelocity != null) {
                                List<Note> kept = new ArrayList<>();
                                for (Note n : p.notes) if (n.vel <= re.maxVelocity) kept.add(n);
                                if (!kept.isEmpty()) p.notes = kept;
                            }
                            if (re.octaveShift != 0) {
                                int sh = re.octaveShift * 12;
                                for (Note n : p.notes) n.key = Math.max(0, Math.min(127, n.key + sh));
                            }
                            if (re.velocityBoostPct > 0) {
                                for (Note n : p.notes) n.vel = CtxCatalog.applyVelocityBoost(n.vel, re.velocityBoostPct);
                            }
                        }
                    }
                    if (!hitRemap) {
                        int[] psrPair = cat.lookupPsrVoice(p.msb, p.lsb, p.tone);
                        if (psrPair != null && psrPair.length == 2) {
                            CtxCatalog.ToneMapping pm = cat.mapToneToModel(psrPair[0], psrPair[1], opt.targetModel);
                            p.casioBank = pm.dstBank; p.casioProg = pm.dstProgram; p.casioName = pm.dstName;
                            psrHits++;
                        }
                    }
                }
            }
        }
        if (psrHits > 0) res.log.add("PSR/XG voice table refined " + psrHits + " melodic part(s).");
        if (opt.enforceDspBudget) enforceDspBudget(r, cat, opt.targetModel, res.log);

        // Write rhythm tracks into AC7
        int tpb = Ac7Codec.ticksPerBar(r.num, r.den);
        int stripped = 0;
        for (Ac7Codec.Element ae : ac7.elements) {
            stripped += Ac7Codec.stripDrumOverrides(ae);
            IrEl ie = r.elements.get(ae.role());
            if (ie == null) {
                for (Ac7Codec.Track tr : ae.tracks) {
                    tr.starter = tr.inDrumSection() ? null : Ac7Codec.makeOthrStarter(tr.role(), ae.role(), null, null, null, null, null);
                    tr.frames = Ac7Codec.encodeTrack(Collections.emptyList(), Ac7Codec.cleanTrackPrefix(tr.role(), tr.inDrumSection(), false), ae.bars * tpb, tr.inDrumSection(), null);
                    tr.rawBytes = null;
                }
                continue;
            }
            if (ie.bars != ae.bars) Ac7Codec.setBars(ae, ie.bars);
            int total = ae.bars * tpb;
            Set<Integer> writtenCodes = new HashSet<>();
            for (Ac7Codec.Track tr : ae.tracks) {
                Part p = writtenCodes.contains(tr.code) ? null : ie.parts.get(tr.role());
                writtenCodes.add(tr.code);
                List<Ac7Codec.NoteEvent> ne = new ArrayList<>();
                if (p != null) for (Note n : p.notes) ne.add(new Ac7Codec.NoteEvent(n.tick, n.dur, n.key, n.vel));
                List<Ac7Codec.CtrlEvent> ce = (opt.preserveControllers && p != null && !tr.inDrumSection()) ? p.ctrls : null;
                tr.starter = tr.inDrumSection() ? null : Ac7Codec.makeOthrStarter(
                    tr.role(), ae.role(),
                    p != null ? p.casioTable : null,
                    p != null ? p.casioBreak : null,
                    p != null ? p.casioInv : null,
                    p != null ? p.casioRetrig : null,
                    p != null ? p.casioFroot : null
                );
                tr.frames = Ac7Codec.encodeTrack(ne, Ac7Codec.cleanTrackPrefix(tr.role(), tr.inDrumSection(), !ne.isEmpty()), total, tr.inDrumSection(), ce);
                tr.rawBytes = null;
            }
        }
        if (stripped > 0) res.log.add("Stripped " + stripped + " template drum override atom(s).");

        // Apply per-element MIXR defaults + tones + volumes + pans
        int[][] mixDefs = {{24,0},{24,0},{10,0},{30,0},{40,0},{40,0},{40,0},{40,0}};
        for (int i = 0; i < Ac7Codec.PART_ROLES.length; i++) {
            Ac7Codec.setMix(ac7, Ac7Codec.PART_ROLES[i], null, null, null, mixDefs[i][0], mixDefs[i][1]);
        }
        List<String> order = new ArrayList<>();
        for (String n : PRIORITY_ELEMENTS) if (r.elements.containsKey(n)) order.add(n);
        for (String n : r.elements.keySet()) if (!order.contains(n)) order.add(n);
        Map<String, Part> best = new HashMap<>();
        Map<String, Integer> fallbackVol = new HashMap<>();
        for (String en : order) {
            for (Part p : r.elements.get(en).parts.values()) {
                Part cur = best.get(p.role);
                if (cur == null || p.notes.size() > cur.notes.size()) best.put(p.role, p);
                if (!fallbackVol.containsKey(p.role) && p.volumeExplicit && p.volume > 0) fallbackVol.put(p.role, p.volume);
            }
        }
        for (Part p : best.values()) {
            int fbv = fallbackVol.getOrDefault(p.role, p.volume);
            Ac7Codec.setMix(ac7, p.role, null, fbv > 0 ? fbv : null, p.pan, null, null);
            if (p.casioProg >= 0 && p.casioBank >= 0) Ac7Codec.setTone(ac7, p.role, p.casioProg, p.casioBank, null);
        }
        for (String drRole : new String[]{"perc", "drum"}) {
            if (!best.containsKey(drRole)) {
                int kp = explicitKits.getOrDefault(drRole, 0);
                Ac7Codec.setTone(ac7, drRole, kp, CtxCatalog.DRUM_BANK, null);
            }
        }
        for (int ei = 0; ei < ac7.elements.size(); ei++) {
            IrEl ie = r.elements.get(ac7.elements.get(ei).role());
            if (ie == null) continue;
            Set<Integer> only = Collections.singleton(ei);
            for (Part p : ie.parts.values()) {
                int vol = (p.volumeExplicit && p.volume > 0) ? p.volume : fallbackVol.getOrDefault(p.role, p.volume);
                Ac7Codec.setMix(ac7, p.role, only, vol > 0 ? vol : null, p.pan, null, null);
                if (p.casioProg >= 0 && p.casioBank >= 0) Ac7Codec.setTone(ac7, p.role, p.casioProg, p.casioBank, only);
            }
        }
        applyEffectProfile(ac7, cat, opt.effectProfile, res.log);

        int maxLen = cat.displayNameLen(opt.targetModel);
        String stem = sourceName == null ? "RHYTHM" : sourceName.replaceFirst("\\.[^.]+$", "");
        String finalName = (opt.rhythmName != null && !opt.rhythmName.trim().isEmpty())
            ? CtxCatalog.abbreviateRhythmName(opt.rhythmName.trim(), maxLen)
            : CtxCatalog.abbreviateRhythmName(stem, maxLen);
        Ac7Codec.setName(ac7, finalName, maxLen);
        Ac7Codec.setTempo(ac7, st.tempoBpm);
        Ac7Codec.remapTones(ac7, cat, opt.targetModel);

        if ("split".equals(opt.variationMode) && ac7.elements.size() >= 12) {
            Ac7Codec.Ac7[] halves = Ac7Codec.split4Var(ac7, cat, opt.targetModel);
            res.primaryAc7 = halves[0];
            String baseFn = CtxCatalog.abbreviateRhythmName(stem, 16);
            for (int h = 0; h < 2; h++) {
                byte[] b = Ac7Codec.build(halves[h]);
                String fn = CtxCatalog.sanitizeFatFilename(baseFn + (h == 0 ? "_A.AC7" : "_B.AC7"));
                res.outputs.add(b); res.filenames.add(fn);
                if (b.length > CtxCatalog.MAX_AC7_BYTES) res.warnings.add(fn + " exceeds 64 KB (" + b.length + " B).");
                res.log.add("Built " + fn + " (" + b.length + " bytes)");
            }
        } else {
            Ac7Codec.Ac7 outObj = ("v3_v4".equals(opt.variationMode) || "v1_v4".equals(opt.variationMode))
                ? Ac7Codec.adaptTo2Var(ac7, opt.variationMode) : ac7;
            res.primaryAc7 = outObj;
            byte[] b = Ac7Codec.build(outObj);
            String fn = CtxCatalog.sanitizeFatFilename(finalName + ".AC7");
            res.outputs.add(b); res.filenames.add(fn);
            if (b.length > CtxCatalog.MAX_AC7_BYTES) res.warnings.add(fn + " exceeds 64 KB (" + b.length + " B).");
            res.log.add("Built " + fn + " (" + b.length + " bytes, name=" + finalName + ")");
        }
        return res;
    }

    private static Map<String, Integer> applyAutoKitDrums(Rhythm r, CtxCatalog cat, String targetModel,
                                                          int dedupeWindow, List<String> log) {
        Map<String, Integer> resolved = new HashMap<>();
        for (String role : new String[]{"perc", "drum"}) {
            Map<Integer, Integer> hist = new HashMap<>();
            Map<String, Integer> votes = new HashMap<>();
            int totalNotes = 0;
            for (IrEl el : r.elements.values()) {
                Part p = el.parts.get(role);
                if (p == null || !p.isDrum() || p.notes.isEmpty()) continue;
                String vk = p.msb + ":" + p.lsb + ":" + p.tone;
                votes.put(vk, votes.getOrDefault(vk, 0) + p.notes.size());
                for (Note n : p.notes) { hist.put(n.key, hist.getOrDefault(n.key, 0) + 1); totalNotes++; }
            }
            if (votes.isEmpty()) continue;
            String topKey = Collections.max(votes.entrySet(), Map.Entry.comparingByValue()).getKey();
            String[] seg = topKey.split(":");
            int msb = Integer.parseInt(seg[0]), lsb = Integer.parseInt(seg[1]), prog = Integer.parseInt(seg[2]);
            CtxCatalog.ToneMapping km = cat.mapYamahaDrumKit(msb, lsb, prog, targetModel);
            int dstBank = km.dstBank, dstProg = km.dstProgram;
            String dstName = km.dstName;

            int latinCount = 0;
            for (Map.Entry<Integer, Integer> en : hist.entrySet()) {
                if (LATIN_PERC_KEYS.contains(en.getKey())) latinCount += en.getValue();
            }
            boolean promoted = false;
            if ("perc".equals(role) && totalNotes >= 6 && (latinCount / (double) totalNotes) >= 0.65
                && msb == 127 && (prog == 0 || prog == 1 || prog == 8 || prog == 16 || prog == 24 || prog == 80)) {
                Catalog.Instrument latinInst = cat.lookup(targetModel, CtxCatalog.DRUM_BANK, 49);
                if (latinInst != null) {
                    dstBank = CtxCatalog.DRUM_BANK; dstProg = latinInst.program; dstName = latinInst.name;
                    promoted = true;
                }
            }

            String mapName = "yamaha-xg-ctx";
            if (msb == 127 && prog == 40) mapName = "yamaha-brush-ctx";
            else if (msb == 127 && prog == 48) mapName = "yamaha-orch-ctx";
            else if (msb == 127 && (prog == 24 || prog == 25 || prog == 27 || prog == 58 || prog == 59 || prog == 64 || prog == 112)) {
                mapName = "yamaha-elec-dance-ctx";
            }
            CtxCatalog.DrumMap dm = cat.getDrumMap(mapName);
            int dropped = 0, merged = 0;
            for (IrEl el : r.elements.values()) {
                Part p = el.parts.get(role);
                if (p == null || !p.isDrum()) continue;
                List<Note> kept = new ArrayList<>();
                for (Note n : p.notes) {
                    Object mapped = dm.apply(n.key, role);
                    if (mapped == null) dropped++;
                    else if (mapped instanceof CtxCatalog.MoveTarget) {
                        n.key = ((CtxCatalog.MoveTarget) mapped).key;
                        kept.add(n);
                    } else {
                        n.key = (Integer) mapped;
                        kept.add(n);
                    }
                }
                int before = kept.size();
                p.notes = dedupe(kept, dedupeWindow);
                merged += Math.max(0, before - p.notes.size());
                p.casioBank = dstBank; p.casioProg = dstProg; p.casioName = dstName;
            }
            resolved.put(role, dstProg);
            log.add(String.format(Locale.ROOT, "Auto-kit %s: Yamaha (%d/%d/%d) -> %s (B%d:P%d) via '%s'%s (dropped=%d, merged=%d)",
                role, msb, lsb, prog, dstName, dstBank, dstProg, mapName, promoted ? " [Latin auto-promoted]" : "", dropped, merged));
        }
        return resolved;
    }

    private static void enforceDspBudget(Rhythm r, CtxCatalog cat, String targetModel, List<String> log) {
        List<String[]> dspRoles = new ArrayList<>(); // [role, totalNotes, prog]
        for (String role : new String[]{"bass", "chord1", "chord2", "chord3", "chord4", "chord5"}) {
            Map<Integer, Integer> dspVotes = new HashMap<>();
            int totalNotes = 0;
            for (IrEl el : r.elements.values()) {
                Part p = el.parts.get(role);
                if (p == null || p.isDrum() || p.casioBank < 0 || p.casioProg < 0) continue;
                totalNotes += p.notes.size();
                if (cat.isDspTone(p.casioBank, p.casioProg)) {
                    int key = (p.casioBank << 8) | p.casioProg;
                    dspVotes.put(key, dspVotes.getOrDefault(key, 0) + Math.max(1, p.notes.size()));
                }
            }
            if (dspVotes.isEmpty()) continue;
            int bestKey = Collections.max(dspVotes.entrySet(), Map.Entry.comparingByValue()).getKey();
            int bestBank = bestKey >> 8, bestProg = bestKey & 0xFF;
            if (dspVotes.size() >= 2) {
                Catalog.Instrument inst = cat.lookup(targetModel, bestBank, bestProg);
                String bname = inst != null ? inst.name : ("B" + bestBank + ":P" + bestProg);
                for (IrEl el : r.elements.values()) {
                    Part p = el.parts.get(role);
                    if (p != null && !p.isDrum() && p.casioBank >= 0) {
                        p.casioBank = bestBank; p.casioProg = bestProg; p.casioName = bname;
                    }
                }
                log.add("DSP drop-out prevention on " + role + ": unified to " + bname);
            }
            dspRoles.add(new String[]{role, Integer.toString(totalNotes), Integer.toString(bestProg)});
        }
        if (dspRoles.size() > 2) {
            dspRoles.sort((a, b) -> Integer.compare(Integer.parseInt(b[1]), Integer.parseInt(a[1])));
            for (int i = 2; i < dspRoles.size(); i++) {
                String role = dspRoles.get(i)[0];
                int prog = Integer.parseInt(dspRoles.get(i)[2]);
                CtxCatalog.ToneMapping nd = cat.bestNonDspTone(targetModel, prog);
                for (IrEl el : r.elements.values()) {
                    Part p = el.parts.get(role);
                    if (p != null && !p.isDrum() && p.casioBank >= 0 && cat.isDspTone(p.casioBank, p.casioProg)) {
                        p.casioBank = nd.dstBank; p.casioProg = nd.dstProgram; p.casioName = nd.dstName;
                    }
                }
                log.add("DSP budget (max 2): downgraded " + role + " -> non-DSP " + nd.dstName);
            }
        }
    }

    private static void applyEffectProfile(Ac7Codec.Ac7 ac7, CtxCatalog cat, String effectProfile, List<String> log) {
        if (effectProfile == null || effectProfile.isEmpty() || "none".equals(effectProfile)) return;
        CtxCatalog.EffectProfile ep = cat.effectProfiles.get(effectProfile);
        if (ep == null) return;
        if (ep.headerTlv != null && ep.headerTlv.length > 0) Ac7Codec.setHeaderDspTlv(ac7, ep.headerTlv);
        for (Map.Entry<String, int[]> en : ep.mix.entrySet()) {
            Ac7Codec.setMix(ac7, en.getKey(), null, null, null, en.getValue()[0], en.getValue()[1]);
        }
        log.add("Applied Casio effect profile '" + effectProfile + "' (" + ep.label + ").");
    }
}
