package org.tonemutant.android;

import org.json.*;
import java.text.Normalizer;
import java.util.*;

/** Pure-Java CT-X model tables, tone remapping, drum kit mapping, community remap.txt, and naming. */
public final class CtxCatalog {
    public static final String MODEL_700_800 = "CT-X700/800";
    public static final String MODEL_3000_5000 = "CT-X3000/5000";
    public static final String MODEL_8000IN_9000IN = "CT-X8000IN/9000IN";
    public static final int DRUM_BANK = 120;
    public static final int USER_TONE_BANK = 65;
    public static final int MAX_AC7_BYTES = 65536;

    public static final Map<Integer, Integer> YAMAHA_TO_CTX_DRUM_KIT;
    public static final Map<Integer, Integer> YAMAHA_MSB126_TO_CTX_DRUM_KIT;
    static {
        Map<Integer, Integer> m = new HashMap<>();
        m.put(0, 0);     // Standard Kit 1 -> Standrd1
        m.put(1, 1);     // Standard Kit 2 -> Standrd2
        m.put(8, 8);     // Room Kit       -> Room Set
        m.put(16, 16);   // Power Kit      -> PowerSet
        m.put(17, 17);   // Rock Kit       -> Rock Set
        m.put(24, 24);   // Electronic Kit -> Elec.Set
        m.put(25, 25);   // Analog Kit     -> DrmMchn1
        m.put(27, 27);   // Dance Kit      -> Dance 2
        m.put(32, 32);   // Jazz Kit       -> Jazz Set
        m.put(40, 40);   // Brush Kit      -> BrushSet
        m.put(48, 48);   // Orchestra Kit  -> Orch.Set
        m.put(58, 25);   // T8 Kit (808)   -> DrmMchn1
        m.put(59, 30);   // T9 Kit (909)   -> DrmMchn2
        m.put(64, 26);   // House Kit      -> Dance 1
        m.put(80, 1);    // PSR-463 Studio/Live Std -> Standrd2
        m.put(87, 16);   // Power Kit alt  -> PowerSet
        m.put(112, 27);  // Dance Kit alt  -> Dance 2
        m.put(126, 51);  // China Kit 2    -> ChinaSet
        YAMAHA_TO_CTX_DRUM_KIT = Collections.unmodifiableMap(m);

        Map<Integer, Integer> m126 = new HashMap<>();
        m126.put(0, 0);    // SFX Kit 1      -> Standrd1
        m126.put(1, 0);    // SFX Kit 2      -> Standrd1
        m126.put(36, 52);  // Arabic Kit     -> ArabicSt
        m126.put(39, 54);  // Indian Kit 1   -> IndianSt
        m126.put(40, 49);  // Cuban Kit      -> LatinSt1
        m126.put(114, 54); // Indian Kit 2   -> IndianSt
        m126.put(124, 51); // China Kit 1    -> ChinaSet
        YAMAHA_MSB126_TO_CTX_DRUM_KIT = Collections.unmodifiableMap(m126);
    }

    public static final class EffectProfile {
        public final String key, label;
        public final byte[] headerTlv;
        public final Map<String, int[]> mix = new HashMap<>(); // role -> [reverb, chorus]
        public EffectProfile(String key, String label, byte[] headerTlv) {
            this.key = key; this.label = label; this.headerTlv = headerTlv;
        }
    }

    public static final class ToneMapping {
        public final int srcBank, srcProgram, dstBank, dstProgram;
        public final String dstName, status;
        public ToneMapping(int sb, int sp, int db, int dp, String name, String status) {
            this.srcBank = sb; this.srcProgram = sp;
            this.dstBank = db; this.dstProgram = dp;
            this.dstName = name; this.status = status;
        }
    }

    public static final class RemapEntry {
        public final int srcMsb, srcLsb, srcProg, dstBank, dstProg, octaveShift, velocityBoostPct;
        public final boolean megaVoice;
        public final Integer maxVelocity;
        public RemapEntry(int sm, int sl, int sp, int db, int dp, int oct, int velBoost, boolean mega, Integer maxVel) {
            this.srcMsb = sm; this.srcLsb = sl; this.srcProg = sp;
            this.dstBank = db; this.dstProg = dp;
            this.octaveShift = oct; this.velocityBoostPct = velBoost;
            this.megaVoice = mega; this.maxVelocity = maxVel;
        }
    }

    public static final class DrumMap {
        public final String name;
        public final Map<Integer, Integer> notes = new HashMap<>(); // null value = drop
        public final Map<String, Map<Integer, Object>> partNotes = new HashMap<>(); // Integer | MoveTarget | null
        public final Map<String, Integer> partKits = new HashMap<>();
        public DrumMap(String name) { this.name = name; }

        public Object apply(int key, String role) {
            Map<Integer, Object> own = partNotes.get(role);
            if (own != null && own.containsKey(key)) return own.get(key);
            if (notes.containsKey(key)) return notes.get(key);
            return key;
        }

        public static DrumMap identity() { return new DrumMap("identity"); }

        public static DrumMap fromJson(String jsonText) throws JSONException {
            JSONObject obj = new JSONObject(jsonText);
            DrumMap dm = new DrumMap(obj.optString("name", "custom"));
            JSONObject nObj = obj.optJSONObject("notes");
            if (nObj != null) {
                Iterator<String> it = nObj.keys();
                while (it.hasNext()) {
                    String k = it.next();
                    int key = Integer.parseInt(k);
                    dm.notes.put(key, nObj.isNull(k) ? null : nObj.getInt(k));
                }
            }
            JSONObject pObj = obj.optJSONObject("parts");
            if (pObj != null) {
                Iterator<String> roles = pObj.keys();
                while (roles.hasNext()) {
                    String role = roles.next();
                    JSONObject cfg = pObj.getJSONObject(role);
                    if (cfg.has("kit")) dm.partKits.put(role, cfg.getInt("kit"));
                    JSONObject pn = cfg.optJSONObject("notes");
                    if (pn != null) {
                        Map<Integer, Object> tbl = new HashMap<>();
                        Iterator<String> ki = pn.keys();
                        while (ki.hasNext()) {
                            String k = ki.next();
                            int key = Integer.parseInt(k);
                            if (pn.isNull(k)) tbl.put(key, null);
                            else {
                                Object v = pn.get(k);
                                if (v instanceof JSONObject) {
                                    JSONObject mv = (JSONObject) v;
                                    tbl.put(key, new MoveTarget(mv.getString("part"), mv.getInt("key")));
                                } else {
                                    tbl.put(key, pn.getInt(k));
                                }
                            }
                        }
                        dm.partNotes.put(role, tbl);
                    }
                }
            }
            return dm;
        }
    }

    public static final class MoveTarget {
        public final String part;
        public final int key;
        public MoveTarget(String part, int key) { this.part = part; this.key = key; }
    }

    public final Catalog baseCatalog;
    private final Map<String, Map<Long, Catalog.Instrument>> byModel = new HashMap<>();
    private final Map<String, List<Catalog.Instrument>> listsByModel = new HashMap<>();
    private final Map<Long, String> fullNames = new HashMap<>();
    private final Set<Long> dspTones = new HashSet<>();
    private final Map<Long, boolean[]> forcedStereo = new HashMap<>();
    private final Map<String, int[]> psrVoices = new HashMap<>();
    private final Map<Integer, int[]> gmFallbackAix = new HashMap<>();
    public final Map<String, EffectProfile> effectProfiles = new LinkedHashMap<>();
    private final Map<String, RemapEntry> remapTable = new HashMap<>();
    public final Map<String, DrumMap> drumMaps = new LinkedHashMap<>();

    public CtxCatalog(Catalog baseCatalog, String ctx800CatalogJson, String remapTxt,
                      String xgDrumMapJson, String twoKitDrumMapJson) {
        this(baseCatalog, ctx800CatalogJson, remapTxt, xgDrumMapJson, twoKitDrumMapJson, null);
    }

    public CtxCatalog(Catalog baseCatalog, String ctx800CatalogJson, String remapTxt,
                      String xgDrumMapJson, String twoKitDrumMapJson, String forcedStereoJson) {
        this(baseCatalog, ctx800CatalogJson, remapTxt, xgDrumMapJson, twoKitDrumMapJson, forcedStereoJson, null, null);
    }

    public CtxCatalog(Catalog baseCatalog, String ctx800CatalogJson, String remapTxt,
                      String xgDrumMapJson, String twoKitDrumMapJson, String forcedStereoJson,
                      String psrVoicesJson, String effectProfilesJson) {
        this.baseCatalog = baseCatalog;
        for (String m : baseCatalog.models) {
            try {
                List<Catalog.Instrument> list = baseCatalog.instruments(m);
                listsByModel.put(m, list);
                Map<Long, Catalog.Instrument> idx = new HashMap<>();
                for (Catalog.Instrument i : list) idx.put(bpKey(i.bank, i.program), i);
                byModel.put(m, idx);
            } catch (JSONException e) {
                listsByModel.put(m, Collections.emptyList());
                byModel.put(m, Collections.emptyMap());
            }
        }
        if (ctx800CatalogJson != null && !ctx800CatalogJson.isEmpty()) {
            try {
                JSONArray arr = new JSONArray(ctx800CatalogJson);
                for (int i = 0; i < arr.length(); i++) {
                    JSONObject o = arr.getJSONObject(i);
                    long k = bpKey(o.getInt("bank"), o.getInt("program"));
                    fullNames.put(k, o.optString("name", ""));
                    if (o.optBoolean("dsp", false)) dspTones.add(k);
                }
            } catch (JSONException ignored) {}
        }
        if (forcedStereoJson != null && !forcedStereoJson.isEmpty()) {
            try {
                JSONArray arr = new JSONArray(forcedStereoJson);
                for (int i = 0; i < arr.length(); i++) {
                    JSONObject o = arr.getJSONObject(i);
                    forcedStereo.put(
                        bpKey(o.getInt("bank"), o.getInt("program")),
                        new boolean[]{o.optBoolean("mono_ctx", false), o.optBoolean("mono_cdp", false)}
                    );
                }
            } catch (JSONException ignored) {}
        }
        if (remapTxt != null && !remapTxt.isEmpty()) parseRemapTable(remapTxt);
        if (psrVoicesJson != null && !psrVoicesJson.isEmpty()) {
            try {
                JSONObject root = new JSONObject(psrVoicesJson);
                JSONObject vObj = root.optJSONObject("voices");
                if (vObj != null) {
                    Iterator<String> ki = vObj.keys();
                    while (ki.hasNext()) {
                        String k = ki.next();
                        JSONArray pair = vObj.getJSONArray(k);
                        if (pair.length() == 2) psrVoices.put(k, new int[]{pair.getInt(0), pair.getInt(1)});
                    }
                }
                JSONObject gmObj = root.optJSONObject("gm_fallback_aix");
                if (gmObj != null) {
                    Iterator<String> ki = gmObj.keys();
                    while (ki.hasNext()) {
                        String k = ki.next();
                        JSONArray pair = gmObj.getJSONArray(k);
                        if (pair.length() == 2) gmFallbackAix.put(Integer.parseInt(k), new int[]{pair.getInt(0), pair.getInt(1)});
                    }
                }
            } catch (JSONException ignored) {}
        }
        if (effectProfilesJson != null && !effectProfilesJson.isEmpty()) {
            try {
                JSONObject root = new JSONObject(effectProfilesJson);
                JSONObject pObj = root.optJSONObject("profiles");
                if (pObj != null) {
                    Iterator<String> ki = pObj.keys();
                    while (ki.hasNext()) {
                        String k = ki.next();
                        JSONObject po = pObj.getJSONObject(k);
                        byte[] hdr = hexToBytes(po.optString("header_tlv_hex", ""));
                        EffectProfile ep = new EffectProfile(k, po.optString("label", k), hdr);
                        JSONObject mx = po.optJSONObject("mix");
                        if (mx != null) {
                            Iterator<String> ri = mx.keys();
                            while (ri.hasNext()) {
                                String role = ri.next();
                                JSONArray rc = mx.getJSONArray(role);
                                if (rc.length() == 2) ep.mix.put(role, new int[]{rc.getInt(0), rc.getInt(1)});
                            }
                        }
                        effectProfiles.put(k, ep);
                    }
                }
            } catch (JSONException ignored) {}
        }
        try {
            if (xgDrumMapJson != null && !xgDrumMapJson.isEmpty()) {
                drumMaps.put("yamaha-xg-ctx", DrumMap.fromJson(xgDrumMapJson));
            }
            if (twoKitDrumMapJson != null && !twoKitDrumMapJson.isEmpty()) {
                drumMaps.put("twokit-std-latin", DrumMap.fromJson(twoKitDrumMapJson));
            }
        } catch (JSONException ignored) {}
        drumMaps.put("identity", DrumMap.identity());
    }

    private static long bpKey(int bank, int prog) { return (((long) bank) << 16) | (prog & 0xFFFFL); }

    private void parseRemapTable(String text) {
        for (String rawLine : text.split("\\r?\\n")) {
            int c = rawLine.indexOf("//");
            String line = (c >= 0 ? rawLine.substring(0, c) : rawLine).trim();
            if (line.isEmpty() || !line.contains("=")) continue;
            String[] eq = line.split("=", 2);
            String[] src = eq[0].trim().split(":");
            if (src.length != 3) continue;
            String[] dstParts = eq[1].trim().split(",");
            String[] dst = dstParts[0].trim().split(":");
            if (dst.length != 2) continue;
            try {
                int sm = Integer.parseInt(src[0].trim());
                int sl = Integer.parseInt(src[1].trim());
                int sp = Integer.parseInt(src[2].trim());
                int db = Integer.parseInt(dst[0].trim());
                int dp = Integer.parseInt(dst[1].trim());
                int oct = 0, vel = 0;
                if (dstParts.length >= 2 && !dstParts[1].trim().isEmpty()) {
                    oct = Math.max(-2, Math.min(2, Integer.parseInt(dstParts[1].trim())));
                }
                if (dstParts.length >= 3 && !dstParts[2].trim().isEmpty()) {
                    vel = Math.max(0, Math.min(100, Integer.parseInt(dstParts[2].trim())));
                }
                String comment = c >= 0 ? rawLine.substring(c + 2).toLowerCase(Locale.ROOT) : "";
                boolean mega = comment.contains("mega");
                Integer maxVel = mega ? 60 : null;
                String key = sm + ":" + sl + ":" + sp;
                if (!remapTable.containsKey(key)) {
                    remapTable.put(key, new RemapEntry(sm, sl, sp, db, dp, oct, vel, mega, maxVel));
                }
            } catch (NumberFormatException ignored) {}
        }
    }

    public int displayNameLen(String model) {
        return MODEL_700_800.equals(model) ? 8 : 12;
    }

    public Catalog.Instrument lookup(String model, int bank, int prog) {
        Map<Long, Catalog.Instrument> idx = byModel.get(model);
        if (idx == null) idx = byModel.get(MODEL_700_800);
        return idx == null ? null : idx.get(bpKey(bank, prog));
    }

    public String fullName(int bank, int prog, String fallback) {
        String fn = fullNames.get(bpKey(bank, prog));
        return (fn != null && !fn.isEmpty()) ? fn : fallback;
    }

    public boolean isDspTone(int bank, int prog) {
        return dspTones.contains(bpKey(bank, prog));
    }

    public boolean isForcedStereo(int bank, int prog, boolean isCdp) {
        boolean[] entry = forcedStereo.get(bpKey(bank, prog));
        if (entry == null) return false;
        return !(isCdp ? entry[1] : entry[0]);
    }

    public RemapEntry lookupCommunityRemap(int msb, int lsb, int prog) {
        RemapEntry e = remapTable.get(msb + ":" + lsb + ":" + prog);
        if (e != null) return e;
        if (msb == 0 && lsb != 0) return remapTable.get("0:0:" + prog);
        return null;
    }

    public static int applyVelocityBoost(int vel, int pct) {
        if (pct <= 0) return Math.max(0, Math.min(127, vel));
        int v = Math.max(0, Math.min(127, vel));
        int gap = 127 - v;
        return Math.max(0, Math.min(127, v + Math.round(gap * pct / 100.0f)));
    }

    public ToneMapping mapToneToModel(int bank, int prog, String targetModel) {
        Catalog.Instrument exact = lookup(targetModel, bank, prog);
        if (exact != null) return new ToneMapping(bank, prog, bank, prog, exact.name, "exact");
        if (bank == USER_TONE_BANK) {
            Catalog.Instrument fb = lookup(targetModel, 1, 0);
            return new ToneMapping(bank, prog, 1, 0, fb != null ? fb.name : "StagePno", "user_tone_fallback");
        }
        if (bank == DRUM_BANK) {
            if (prog == 75) {
                Catalog.Instrument fb = lookup(targetModel, DRUM_BANK, 0);
                return new ToneMapping(bank, prog, DRUM_BANK, 0, fb != null ? fb.name : "Standrd1", "drum_fallback");
            }
            Catalog.Instrument fb = lookup(targetModel, DRUM_BANK, 0);
            return new ToneMapping(bank, prog, DRUM_BANK, 0, fb != null ? fb.name : "Standrd1", "drum_fallback");
        }
        List<Catalog.Instrument> list = listsByModel.getOrDefault(targetModel, Collections.emptyList());
        Catalog.Instrument gm0 = lookup(targetModel, 0, prog);
        if (gm0 != null) return new ToneMapping(bank, prog, 0, prog, gm0.name, "gm_program_match");
        for (Catalog.Instrument cand : list) {
            if (cand.bank != DRUM_BANK && cand.program == prog) {
                return new ToneMapping(bank, prog, cand.bank, cand.program, cand.name, "gm_program_match");
            }
        }
        Catalog.Instrument p0 = lookup(targetModel, 0, 0);
        return new ToneMapping(bank, prog, 0, 0, p0 != null ? p0.name : "Piano 1", "legacy_fallback");
    }

    public void registerDrumMapJson(String name, String jsonText) {
        if (jsonText == null || jsonText.isEmpty()) return;
        try { drumMaps.put(name, DrumMap.fromJson(jsonText)); } catch (JSONException ignored) {}
    }

    private static byte[] hexToBytes(String hex) {
        if (hex == null || hex.trim().isEmpty()) return new byte[0];
        String s = hex.trim();
        int n = s.length() / 2;
        byte[] out = new byte[n];
        for (int i = 0; i < n; i++) out[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16);
        return out;
    }

    public int[] lookupPsrVoice(int msb, int lsb, int prog) {
        int[] v = psrVoices.get(msb + ":" + lsb + ":" + prog);
        if (v != null) return v;
        return gmFallbackAix.get(prog);
    }

    public ToneMapping bestNonDspTone(String model, int prog) {
        List<Catalog.Instrument> list = listsByModel.getOrDefault(model, Collections.emptyList());
        Catalog.Instrument best = null;
        int bestScore = Integer.MAX_VALUE;
        for (Catalog.Instrument cand : list) {
            if (cand.bank == DRUM_BANK || cand.bank == USER_TONE_BANK || cand.program != prog) continue;
            if (isDspTone(cand.bank, cand.program)) continue;
            int pref = (cand.bank >= 1 && cand.bank < 40) ? 0 : (cand.bank == 0 ? 1000 : 2000);
            int score = pref + cand.bank;
            if (score < bestScore) { bestScore = score; best = cand; }
        }
        if (best != null) return new ToneMapping(best.bank, best.program, best.bank, best.program, best.name, "non_dsp");
        Catalog.Instrument gm0 = lookup(model, 0, Math.max(0, Math.min(127, prog)));
        if (gm0 != null) return new ToneMapping(0, prog, 0, prog, gm0.name, "gm_fallback");
        return new ToneMapping(0, prog, 0, Math.max(0, Math.min(127, prog)), "P" + prog, "gm_fallback");
    }

    public ToneMapping mapYamahaDrumKit(int msb, int lsb, int prog, String targetModel) {
        if (msb == 0) return mapToneToModel(0, prog, targetModel);
        int dstProg = (msb == 126)
            ? YAMAHA_MSB126_TO_CTX_DRUM_KIT.getOrDefault(prog, 0)
            : YAMAHA_TO_CTX_DRUM_KIT.getOrDefault(prog, 0);
        Catalog.Instrument inst = lookup(targetModel, DRUM_BANK, dstProg);
        if (inst != null) return new ToneMapping(DRUM_BANK, prog, DRUM_BANK, inst.program, inst.name, "drum_kit");
        Catalog.Instrument fb = lookup(targetModel, DRUM_BANK, 0);
        return new ToneMapping(DRUM_BANK, prog, DRUM_BANK, 0, fb != null ? fb.name : "Standrd1", "drum_fallback");
    }

    public DrumMap getDrumMap(String name) {
        DrumMap dm = drumMaps.get(name);
        return dm != null ? dm : DrumMap.identity();
    }

    public static String abbreviateRhythmName(String rawName, int maxLen) {
        String s = rawName == null ? "" : rawName;
        s = Normalizer.normalize(s, Normalizer.Form.NFKD).replaceAll("\\p{M}+", "");
        s = s.replaceAll("[^A-Za-z0-9 ]+", " ").trim().replaceAll("\\s+", " ");
        if (s.isEmpty()) return "RHYTHM".substring(0, Math.min(6, maxLen));
        // Separate camelCase words
        s = s.replaceAll("([a-z])([A-Z])", "$1 $2");
        String[] parts = s.split("\\s+");
        StringBuilder compact = new StringBuilder();
        for (String p : parts) compact.append(p);
        if (compact.length() <= maxLen) return compact.toString();
        String suffix = "";
        String last = parts[parts.length - 1];
        if (last.matches("(?i)(\\d+|II|III|IV)")) {
            suffix = last;
        }
        StringBuilder out = new StringBuilder();
        int budget = Math.max(1, maxLen - suffix.length());
        int perWord = Math.max(2, budget / Math.max(1, parts.length - (suffix.isEmpty() ? 0 : 1)));
        int limit = parts.length - (suffix.isEmpty() ? 0 : 1);
        for (int i = 0; i < limit && out.length() < budget; i++) {
            String w = parts[i];
            int take = Math.min(Math.min(perWord, w.length()), budget - out.length());
            out.append(w, 0, take);
        }
        String result = out.toString() + suffix;
        return result.length() > maxLen ? result.substring(0, maxLen) : result;
    }

    public static String sanitizeFatFilename(String name) {
        String n = name == null ? "rhythm.AC7" : name.trim();
        String lower = n.toLowerCase(Locale.ROOT);
        String base = lower.endsWith(".ac7") ? n.substring(0, n.length() - 4) : n;
        base = base.replaceAll("[\\\\/:*?\"<>|]+", "_").replaceAll("[. ]+$", "").trim();
        if (base.isEmpty()) base = "rhythm";
        return base + ".AC7";
    }
}
