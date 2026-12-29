package org.tonemutant.android;

import org.junit.*;
import static org.junit.Assert.*;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Pure-Java unit tests for AC7, Yamaha STY, RBK, CtxCatalog, and USB User Rhythm HBR/HBS. */
public class CtxStudioJavaTest {
    private static CtxCatalog loadCatalog() throws Exception {
        String catJson = readRes("catalog.json");
        String ctx800 = readRes("ctx800_tone_catalog.json");
        String remap = readRes("ac7editor_remap.txt");
        String xg = readRes("maps/yamaha-xg-ctx.json");
        String two = readRes("maps/twokit-std-latin.json");
        String fs = readRes("forced_stereo_tones.json");
        String psr = readRes("yamaha_psr_ctx_voices.json");
        String eff = readRes("ctx_effect_profiles.json");
        CtxCatalog cat = new CtxCatalog(new Catalog(catJson), ctx800, remap, xg, two, fs, psr, eff);
        cat.registerDrumMapJson("yamaha-brush-ctx", readRes("maps/yamaha-brush-ctx.json"));
        cat.registerDrumMapJson("yamaha-elec-dance-ctx", readRes("maps/yamaha-elec-dance-ctx.json"));
        cat.registerDrumMapJson("yamaha-orch-ctx", readRes("maps/yamaha-orch-ctx.json"));
        cat.registerDrumMapJson("yamaha-latin-perc-ctx", readRes("maps/yamaha-latin-perc-ctx.json"));
        return cat;
    }

    private static String readRes(String name) throws Exception {
        try (InputStream in = CtxStudioJavaTest.class.getClassLoader().getResourceAsStream(name)) {
            assertNotNull("Missing test resource: " + name, in);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) != -1) out.write(buf, 0, n);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private static byte[] vlq(int v) {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        int buf = v & 0x7F;
        while ((v >>>= 7) != 0) { buf <<= 8; buf |= (v & 0x7F) | 0x80; }
        while (true) { b.write(buf & 0xFF); if ((buf & 0x80) != 0) buf >>>= 8; else break; }
        return b.toByteArray();
    }

    private static void ev(ByteArrayOutputStream tr, int delta, int... bytes) throws IOException {
        tr.write(vlq(delta));
        for (int b : bytes) tr.write(b & 0xFF);
    }

    private static byte[] chunk(String tag, byte[] body) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(tag.getBytes(StandardCharsets.US_ASCII));
        out.write(ByteBuffer.allocate(4).order(ByteOrder.BIG_ENDIAN).putInt(body.length).array());
        out.write(body);
        return out.toByteArray();
    }

    private static byte[] buildSyntheticSty() throws IOException {
        ByteArrayOutputStream tr = new ByteArrayOutputStream();
        // Tempo 120 BPM, 4/4, SFF1
        ev(tr, 0, (byte) 0xFF, 0x51, 0x03, 0x07, (byte) 0xA1, 0x20);
        ev(tr, 0, (byte) 0xFF, 0x58, 0x04, 0x04, 0x02, 0x18, 0x08);
        byte[] sff1 = "SFF1".getBytes(StandardCharsets.US_ASCII);
        ev(tr, 0, (byte) 0xFF, 0x06, (byte) sff1.length); tr.write(sff1);

        // Program changes + CC7 per section
        ev(tr, 0, (byte) 0xB9, 0, 127); ev(tr, 0, (byte) 0xC9, 0);
        ev(tr, 0, (byte) 0xBA, 0, 0); ev(tr, 0, (byte) 0xCA, 33);
        ev(tr, 0, (byte) 0xBB, 0, 0); ev(tr, 0, (byte) 0xCB, 0);
        ev(tr, 0, (byte) 0xBC, 0, 0); ev(tr, 0, (byte) 0xCC, 54);

        // Main A (1 bar = 384 ticks)
        byte[] ma = "Main A".getBytes(StandardCharsets.US_ASCII);
        ev(tr, 0, (byte) 0xFF, 0x06, (byte) ma.length); tr.write(ma);
        ev(tr, 0, (byte) 0xBC, 7, 48); // chord2 vol=48 in Main A
        ev(tr, 0, (byte) 0x99, 34, 100); // Open Rim -> 37 Side Stick
        ev(tr, 2, (byte) 0x99, 37, 105); // 2 ticks later -> must dedupe with window=4!
        ev(tr, 24, (byte) 0x99, 36, 110); // off-grid kick at tick 26 -> quantize 1/16 snaps to 24
        ev(tr, 0, (byte) 0x99, 12, 90);   // stray note < 27 -> dropped by yamaha-xg-ctx
        ev(tr, 0, (byte) 0x9A, 36, 95); ev(tr, 0, (byte) 0x9B, 60, 80); ev(tr, 0, (byte) 0x9C, 72, 85);
        ev(tr, 358, (byte) 0x8A, 36, 0); ev(tr, 0, (byte) 0x8B, 60, 0); ev(tr, 0, (byte) 0x8C, 72, 0);

        // Ending B (1 bar) -> promoted to Ending1, chord2 vol=90
        byte[] eb = "Ending B".getBytes(StandardCharsets.US_ASCII);
        ev(tr, 0, (byte) 0xFF, 0x06, (byte) eb.length); tr.write(eb);
        ev(tr, 0, (byte) 0xBC, 7, 90);
        ev(tr, 0, (byte) 0x9C, 60, 80); ev(tr, 384, (byte) 0x8C, 60, 0);
        ev(tr, 0, (byte) 0xFF, 0x2F, 0x00);

        // CASM: Main A Maj7 ntt=1 on ch12->ch12, Ending B Maj ntt=4 ("M-m Only M") on ch13->ch13
        byte[] ctabMain = new byte[27];
        ctabMain[0] = 11; System.arraycopy("Chord1  ".getBytes(StandardCharsets.US_ASCII), 0, ctabMain, 1, 8);
        ctabMain[9] = 11; ctabMain[11] = 0x0F; ctabMain[12] = (byte) 0xFF;
        ctabMain[18] = 0; ctabMain[19] = 2; ctabMain[20] = 0; ctabMain[21] = 1; ctabMain[22] = 7; ctabMain[25] = 1;

        byte[] ctabEnd = new byte[27];
        ctabEnd[0] = 12; System.arraycopy("Chord2  ".getBytes(StandardCharsets.US_ASCII), 0, ctabEnd, 1, 8);
        ctabEnd[9] = 12; ctabEnd[11] = 0x0F; ctabEnd[12] = (byte) 0xFF;
        ctabEnd[18] = 0; ctabEnd[19] = 0; ctabEnd[20] = 0; ctabEnd[21] = 4; ctabEnd[22] = 7; ctabEnd[25] = 1;

        ByteArrayOutputStream cseg1 = new ByteArrayOutputStream();
        cseg1.write(chunk("Sdec", "Main A".getBytes(StandardCharsets.US_ASCII)));
        cseg1.write(chunk("Ctab", ctabMain));
        ByteArrayOutputStream cseg2 = new ByteArrayOutputStream();
        cseg2.write(chunk("Sdec", "Ending B".getBytes(StandardCharsets.US_ASCII)));
        cseg2.write(chunk("Ctab", ctabEnd));
        ByteArrayOutputStream casm = new ByteArrayOutputStream();
        casm.write(chunk("CSEG", cseg1.toByteArray()));
        casm.write(chunk("CSEG", cseg2.toByteArray()));

        ByteArrayOutputStream file = new ByteArrayOutputStream();
        file.write(chunk("MThd", ByteBuffer.allocate(6).order(ByteOrder.BIG_ENDIAN).putShort((short) 0).putShort((short) 1).putShort((short) 96).array()));
        file.write(chunk("MTrk", tr.toByteArray()));
        file.write(chunk("CASM", casm.toByteArray()));
        return file.toByteArray();
    }

    @Test public void ac7ScratchRoundtripFfDeltaOneShotAndMixrRepatch() {
        Ac7Codec.Ac7 scratch = Ac7Codec.buildScratchAc7("TestRhy1", 128, 4, 4, null);
        byte[] raw = Ac7Codec.build(scratch);
        Ac7Codec.Ac7 parsed = Ac7Codec.parse(raw);
        assertArrayEquals(raw, Ac7Codec.build(parsed));
        assertEquals(6, parsed.elements.size());
        assertEquals(12, parsed.tracksIn("DRUM").size());
        assertEquals(36, parsed.tracksIn("OTHR").size());

        // Encode track with long rest (>255 ticks) and one-shot drum
        List<Ac7Codec.NoteEvent> hits = Arrays.asList(new Ac7Codec.NoteEvent(0, 24, 36, 110));
        List<Ac7Codec.Frame> frames = Ac7Codec.encodeTrack(hits, Ac7Codec.cleanTrackPrefix("drum", true, true), 384, true, null);
        assertTrue(frames.stream().anyMatch(f -> f.code == Ac7Codec.META && f.val > 0));
        assertFalse(frames.stream().anyMatch(f -> f.isNote() && f.val == 0));
        Ac7Codec.Track tr = new Ac7Codec.Track(0x00, "DRUM", 0, null, null);
        tr.frames = frames;
        assertEquals(384, tr.totalTicks());

        // PackChordParam bit layout: inv << 2
        byte[] starter = Ac7Codec.makeOthrStarter("chord1", "Variation1", 6, 8, 1, 0, 0);
        assertArrayEquals(new byte[]{0x06, (byte) 0x84, 0x00}, starter);
    }

    @Test public void styConverterCasmMinorTablesAntibounceQuantizeAndPerElementMixr() throws Exception {
        CtxCatalog cat = loadCatalog();
        StyConverter.Options opt = new StyConverter.Options();
        opt.targetModel = CtxCatalog.MODEL_700_800;
        opt.drumDedupeWindow = 4;
        opt.drumQuantize = "1/16";
        opt.chordFix = "casm-7th";
        opt.drumMapName = "yamaha-xg-ctx";

        StyConverter.Result res = StyConverter.convert(buildSyntheticSty(), "MiEstiloPerú.STY", cat, opt);
        assertEquals(1, res.outputs.size());
        Ac7Codec.Ac7 out = Ac7Codec.parse(res.outputs.get(0));
        assertArrayEquals(res.outputs.get(0), Ac7Codec.build(out));

        // 1. Variation1 drum: stray key 12 dropped, double 34/37 deduped, kick snapped to tick 24
        List<Ac7Codec.NoteEvent> drums = out.elements.get(1).track("drum").notes();
        assertEquals(2, drums.size());
        assertFalse(drums.stream().anyMatch(n -> n.key < 27));
        assertEquals(37, drums.get(0).key);
        assertEquals(24, drums.get(1).tick);

        // 2. CASM tables: Var1 chord1 (Maj7 ntt=1) -> table 8 (phrase); Ending1 chord2 (Maj ntt=4) -> table 11 (intro n-minor)
        assertEquals(8, out.elements.get(1).track("chord1").starter[0]);
        assertEquals(11, out.elements.get(5).track("chord2").starter[0]);

        // 3. Per-element MIXR volume on chord2: Var1=48, Ending1=90
        assertEquals(48, Ac7Codec.mixerRow(out, 1, 4)[2]);
        assertEquals(90, Ac7Codec.mixerRow(out, 5, 4)[2]);

        // 4. Abbreviation helper
        String ab = CtxCatalog.abbreviateRhythmName("CarnavalPaitan", 8);
        assertTrue(ab.length() <= 8);
    }

    @Test public void rbkCodecRoundtripAndCrc() {
        byte[] reg = {0x10, 6, 0, 1, 48, 0, 32, 0, 0x11, 3, 127, 90, 100, 0x12, 3, 64, 64, 64, (byte) 0xFF, 0};
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] kb = Arrays.copyOf("CT-X700".getBytes(StandardCharsets.US_ASCII), 16);
        out.write(kb, 0, 16);
        out.write("RBKH".getBytes(StandardCharsets.US_ASCII), 0, 4);
        out.write(ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(0).array(), 0, 4);
        for (int i = 0; i < 4; i++) {
            out.write("REGH".getBytes(StandardCharsets.US_ASCII), 0, 4);
            out.write(ByteBuffer.allocate(12).order(ByteOrder.LITTLE_ENDIAN).putInt(0).putInt((int) Protocol.crc(reg)).putInt(reg.length).array(), 0, 12);
            out.write(reg, 0, reg.length);
            out.write("EODA".getBytes(StandardCharsets.US_ASCII), 0, 4);
        }
        RbkCodec.RbkBank bank = RbkCodec.parse(out.toByteArray());
        assertEquals("CT-X700", bank.keyboard);
        assertEquals(4, bank.slots.size());
        bank.slots.get(0).setVolumes(110, 55, 80);
        byte[] saved = RbkCodec.build(bank);
        RbkCodec.RbkBank reloaded = RbkCodec.parse(saved);
        assertArrayEquals(new int[]{110, 55, 80}, reloaded.slots.get(0).getVolumes());
    }

    @Test public void usbRhythmUploadAndReadbackCategory30() throws Exception {
        byte[] ac7 = Ac7Codec.build(Ac7Codec.buildScratchAc7("UsbTest1", 120, 4, 4, null));
        ByteArrayOutputStream stored = new ByteArrayOutputStream();
        final MidiSession[] holder = new MidiSession[1];
        MidiSession.Transport fake = new MidiSession.Transport() {
            boolean connected = true;
            int idx = 0;
            boolean downloading = false;
            public boolean connected() { return connected; }
            public void send(byte[] p) {
                int cmd = p[5] & 0xFF;
                if (cmd == 8) {
                    downloading = (p[6] == 2);
                    idx = 0;
                    holder[0].receive(Protocol.join(Protocol.header(10), new byte[]{0, 0, 0, 0, (byte) 247}));
                } else if (cmd == 5) {
                    byte[] data = Protocol.bulkData(p);
                    stored.write(data, 0, data.length);
                    holder[0].receive(Protocol.join(Protocol.command(10, 30, 1, 6)));
                } else if (cmd == 4 || (cmd == 10 && downloading)) {
                    byte[] src = stored.toByteArray();
                    int off = idx * 128;
                    if (off < src.length) {
                        byte[] chunk = Arrays.copyOfRange(src, off, Math.min(off + 128, src.length));
                        holder[0].receive(Protocol.bulk(30, 1, 6, chunk));
                        idx++;
                    } else {
                        downloading = false;
                        holder[0].receive(Protocol.command(13, 30, 1, 6));
                    }
                }
            }
        };
        MidiSession session = new MidiSession(fake);
        holder[0] = session;
        session.begin();
        session.uploadRhythm(6, ac7);
        assertArrayEquals(ac7, stored.toByteArray());
        byte[] dl = session.downloadRhythm(6);
        assertArrayEquals(ac7, dl);
    }

    private static Ac7Codec.Ac7 make12ElAc7(String name, int num, int den) {
        Ac7Codec.Ac7 base = Ac7Codec.buildScratchAc7(name, 120, num, den, null);
        int mcode = Ac7Codec.meterCode(num, den);
        int tpb = Ac7Codec.ticksPerBar(num, den);
        List<Ac7Codec.Element> els = new ArrayList<>();
        int elTotal = 0;
        for (int e = 0; e < 12; e++) {
            int bars = (e == 3 || e == 4 || e == 9 || e == 10) ? 1 : ((e == 0 || e == 5 || e == 6 || e == 11) ? 2 : 4);
            byte[] elRaw = new byte[63];
            System.arraycopy("ELMT".getBytes(StandardCharsets.US_ASCII), 0, elRaw, 0, 4);
            elRaw[4] = 63; elRaw[5] = 0;
            int p = 6;
            elRaw[p++] = 0x01; elRaw[p++] = 0x01; elRaw[p++] = (byte) mcode;
            elRaw[p++] = 0x06; elRaw[p++] = 0x01; elRaw[p++] = (byte) bars;
            elRaw[p++] = 0x07; elRaw[p++] = 0x01; elRaw[p++] = 8;
            elRaw[p++] = 0x20; elRaw[p++] = 16;
            for (int k = 0; k < 2; k++) { int idx = (2 * e + k) | 0x8000; elRaw[p++] = (byte) idx; elRaw[p++] = (byte) (idx >> 8); }
            for (int k = 0; k < 6; k++) { int idx = (6 * e + k) | 0x8000; elRaw[p++] = (byte) idx; elRaw[p++] = (byte) (idx >> 8); }
            elRaw[p++] = 0x21; elRaw[p++] = 16;
            for (int k = 0; k < 8; k++) { int idx = (8 * e + k) | 0x8000; elRaw[p++] = (byte) idx; elRaw[p++] = (byte) (idx >> 8); }
            elRaw[p++] = 0x22; elRaw[p++] = 8;
            for (int c : Ac7Codec.DEFAULT_CODES) elRaw[p++] = (byte) c;
            elRaw[p++] = (byte) 0xFF; elRaw[p] = 0x00;

            List<Integer> cl = new ArrayList<>();
            for (int c : Ac7Codec.DEFAULT_CODES) cl.add(c);
            Ac7Codec.Element el = new Ac7Codec.Element(e, elRaw, bars, cl);
            for (int k = 0; k < 8; k++) {
                boolean d = k < 2;
                String role = Ac7Codec.PART_ROLES[k];
                int sidx = d ? (2 * e + k) : (6 * e + (k - 2));
                List<Ac7Codec.NoteEvent> notes = new ArrayList<>();
                if (k == 2) { notes.add(new Ac7Codec.NoteEvent(0, 96, 36 + e, 100)); }
                if (k == 3) { notes.add(new Ac7Codec.NoteEvent(0, 96, 60, 100)); notes.add(new Ac7Codec.NoteEvent(192, 96, 64, 100)); }
                byte[] st = d ? null : Ac7Codec.makeOthrStarter(role, el.role(), null, null, null, null, null);
                Ac7Codec.Track tr = new Ac7Codec.Track(Ac7Codec.DEFAULT_CODES[k], d ? "DRUM" : "OTHR", sidx, null, st);
                tr.frames = Ac7Codec.encodeTrack(notes, Ac7Codec.cleanTrackPrefix(role, d, !notes.isEmpty()), bars * tpb, d, null);
                el.tracks.add(tr);
            }
            els.add(el);
            elTotal += elRaw.length;
        }
        int commonSize = 7 + 4 * 12 + base.fileParams.length + elTotal;
        byte[] dirHead = new byte[]{(byte) 0xFF, (byte) 0xFF, (byte) 0xFF, 0x07, (byte) (commonSize & 0xFF), (byte) ((commonSize >> 8) & 0xFF), 12};
        int count = 12 * 8;
        int mBase = 10 + 4 * count;
        int mSize = mBase + 6 * count;
        byte[] mixr = new byte[mSize];
        System.arraycopy("MIXR".getBytes(StandardCharsets.US_ASCII), 0, mixr, 0, 4);
        ByteBuffer mb = ByteBuffer.wrap(mixr).order(ByteOrder.LITTLE_ENDIAN);
        mb.putInt(4, mSize); mb.putShort(8, (short) count);
        for (int i = 0; i < count; i++) mb.putInt(10 + 4 * i, 0x1C + commonSize + mBase + 6 * i);
        for (int e = 0; e < 12; e++) for (int k = 0; k < 8; k++) {
            int o = mBase + 6 * (e * 8 + k);
            mixr[o] = (byte) k; mixr[o + 1] = (byte) (k < 2 ? 120 : 0);
            mixr[o + 2] = 100; mixr[o + 3] = 64; mixr[o + 4] = 40; mixr[o + 5] = 0;
        }
        Ac7Codec.Ac7 out = new Ac7Codec.Ac7();
        out.dirHead = dirHead; out.fileParams = base.fileParams; out.mixr = mixr;
        out.drumHead = base.drumHead; out.othrHead = base.othrHead; out.elements = els;
        return out;
    }

    @Test public void ac7OversizedElmtAndOrphanStreamRoundtrip() {
        Ac7Codec.Ac7 a = Ac7Codec.buildScratchAc7("BugJava1", 120, 4, 4, null);
        Ac7Codec.Element el2 = a.elements.get(2);
        int staleLen = el2.raw.length;
        byte[] expanded = Arrays.copyOf(el2.raw, el2.raw.length + 6);
        int tail = el2.raw.length - 2;
        expanded[tail] = 0x36; expanded[tail + 1] = 4; expanded[tail + 2] = 0;
        expanded[tail + 3] = 9; expanded[tail + 4] = 0; expanded[tail + 5] = 2;
        expanded[tail + 6] = (byte) 0xFF; expanded[tail + 7] = 0;
        expanded[4] = (byte) (staleLen & 0xFF); expanded[5] = (byte) ((staleLen >> 8) & 0xFF);
        el2.raw = expanded;
        byte[] raw1 = Ac7Codec.build(a);
        assertArrayEquals(raw1, Ac7Codec.build(Ac7Codec.parse(raw1)));

        Ac7Codec.Ac7 b = Ac7Codec.buildScratchAc7("OrphJva", 120, 4, 4, null);
        Ac7Codec.Ac7 pb = Ac7Codec.parse(Ac7Codec.build(b));
        pb.drumStreams.add(new byte[]{0, (byte) 0xE5, 0, 0, (byte) 0xFC, 0});
        byte[] raw2 = Ac7Codec.build(pb);
        assertArrayEquals(raw2, Ac7Codec.build(Ac7Codec.parse(raw2)));
    }

    @Test public void ac7SwapFadeTrackSettingsOctaveMergeAndAudit() throws Exception {
        CtxCatalog cat = loadCatalog();
        Ac7Codec.Ac7 a = make12ElAc7("EnhJava", 4, 4);
        int v1Key = a.elements.get(1).track("bass").notes().get(0).key;
        int v3Key = a.elements.get(7).track("bass").notes().get(0).key;
        Ac7Codec.Ac7 sw = Ac7Codec.swapVariationBlocks(a);
        assertEquals(v3Key, sw.elements.get(1).track("bass").notes().get(0).key);
        assertEquals(v1Key, sw.elements.get(7).track("bass").notes().get(0).key);

        Ac7Codec.Ac7 faded = Ac7Codec.applyFade(a, "both", "var1", 2, 15);
        assertEquals(8, faded.elements.get(0).bars);
        assertEquals(8, faded.elements.get(5).bars);
        List<Ac7Codec.NoteEvent> inN = faded.elements.get(0).track("chord1").notes();
        List<Ac7Codec.NoteEvent> enN = faded.elements.get(5).track("chord1").notes();
        assertTrue(inN.get(0).vel < inN.get(inN.size() - 1).vel);
        assertTrue(enN.get(0).vel > enN.get(enN.size() - 1).vel);

        Ac7Codec.editTrackSettings(a, 3, 8, 5, 1, 2, true, 36, 84);
        Ac7Codec.TrackSettings ts = Ac7Codec.getTrackSettings(a, 3);
        assertEquals(8, ts.chordTable);
        assertEquals(5, ts.breakpoint);
        assertTrue(ts.fRoot);
        assertEquals(36, ts.lowLimit);
        assertEquals(84, ts.highLimit);

        Ac7Codec.shiftOrMirrorPart(a, 3, 1, -1);
        Set<Integer> keys = new HashSet<>();
        for (Ac7Codec.NoteEvent n : a.elements.get(1).track("chord1").notes()) keys.add(n.key);
        assertEquals(new HashSet<>(Arrays.asList(60, 64, 72, 76)), keys);

        Ac7Codec.Ac7 src = make12ElAc7("SrcJava", 4, 4);
        Ac7Codec.setTone(src, "bass", 35, 0, Collections.singleton(2));
        Ac7Codec.Ac7 merged = Ac7Codec.mergeElement(a, src, 2, 1);
        assertEquals(35, Ac7Codec.mixerRow(merged, 1, 2)[0]);

        Ac7Codec.setTone(merged, "chord4", 0, 3, null);
        Ac7Codec.setMix(merged, "chord4", null, null, 0, null, null);
        Ac7Codec.AuditReport rep = Ac7Codec.audit(merged, cat, CtxCatalog.MODEL_700_800);
        assertTrue(rep.forcedStereoPannedParts.contains("chord4"));
        assertTrue(cat.isForcedStereo(3, 0, false));
        assertTrue(cat.isForcedStereo(0, 0, false));   // GM PIANO 1 is Forced Stereo on CT-X
        assertFalse(cat.isForcedStereo(0, 33, false)); // GM Fingered Bass is mono-compatible
    }

    @Test public void rbkUtilityPresetsAndForcedStereoWarnings() throws Exception {
        CtxCatalog cat = loadCatalog();
        RbkCodec.RbkBank bank = new RbkCodec.RbkBank("CT-X700", 0);
        for (int i = 0; i < 4; i++) {
            byte[] d = new byte[]{0x10, 6, 0, 3, 0, 0, 0, 0, 0x11, 3, 100, 100, 100, 0x12, 3, 64, 64, 64, (byte) 0xFF, 0};
            bank.slots.add(new RbkCodec.Slot(i, 0, d));
        }
        List<String> warns = RbkCodec.applyUtilityPreset(bank, "pan_bank_1", cat);
        assertFalse(warns.isEmpty());
        assertArrayEquals(new int[]{0, 0, 127}, bank.slots.get(0).getPans());
        byte[] built = RbkCodec.build(bank);
        RbkCodec.RbkBank parsed = RbkCodec.parse(built);
        assertEquals(4, parsed.slots.size());
    }

    @Test public void threeBlocksPsrVoicesAutoKitAndEffectProfiles() throws Exception {
        CtxCatalog cat = loadCatalog();
        // Block 1: PSR voice lookup & non-DSP fallback
        int[] fb = cat.lookupPsrVoice(0, 18, 33);
        assertNotNull(fb);
        assertEquals(1, fb[0]); assertEquals(33, fb[1]);
        assertFalse(cat.isDspTone(cat.bestNonDspTone(CtxCatalog.MODEL_700_800, 17).dstBank,
            cat.bestNonDspTone(CtxCatalog.MODEL_700_800, 17).dstProgram));

        // Block 2: Expanded Yamaha MSB 127 & 126 drum kits + kit-specific maps
        assertEquals(1, cat.mapYamahaDrumKit(127, 0, 80, CtxCatalog.MODEL_700_800).dstProgram);
        assertEquals(49, cat.mapYamahaDrumKit(126, 0, 40, CtxCatalog.MODEL_700_800).dstProgram);
        assertEquals(40, cat.mapYamahaDrumKit(127, 0, 40, CtxCatalog.MODEL_700_800).dstProgram);
        assertEquals(48, cat.mapYamahaDrumKit(127, 0, 48, CtxCatalog.MODEL_700_800).dstProgram);
        assertTrue(cat.drumMaps.containsKey("yamaha-brush-ctx"));
        assertTrue(cat.drumMaps.containsKey("yamaha-elec-dance-ctx"));
        assertTrue(cat.drumMaps.containsKey("yamaha-orch-ctx"));
        assertTrue(cat.drumMaps.containsKey("yamaha-latin-perc-ctx"));

        // Block 3: Effect profile injects valid header TLV and roundtrips byte-exact
        CtxCatalog.EffectProfile ep = cat.effectProfiles.get("ballad");
        assertNotNull(ep);
        assertTrue(ep.headerTlv.length > 0);
        Ac7Codec.Ac7 a = Ac7Codec.buildScratchAc7("EffJava", 120, 4, 4, null);
        assertTrue(Ac7Codec.setHeaderDspTlv(a, ep.headerTlv));
        byte[] raw = Ac7Codec.build(a);
        assertArrayEquals(raw, Ac7Codec.build(Ac7Codec.parse(raw)));
        assertTrue(Ac7Codec.audit(Ac7Codec.parse(raw), cat, CtxCatalog.MODEL_700_800).hasHeaderDsp);

        // End-to-end synthetic STY conversion with auto-kit + ballad effects + 2-DSP budget
        StyConverter.Options opt = new StyConverter.Options();
        opt.drumMapName = "auto-kit";
        opt.effectProfile = "ballad";
        opt.enforceDspBudget = true;
        StyConverter.Result res = StyConverter.convert(buildSyntheticSty(), "Demo.STY", cat, opt);
        assertEquals(1, res.outputs.size());
        Ac7Codec.Ac7 outAc7 = Ac7Codec.parse(res.outputs.get(0));
        Ac7Codec.AuditReport audit = Ac7Codec.audit(outAc7, cat, CtxCatalog.MODEL_700_800);
        assertTrue(audit.hasHeaderDsp);
        assertTrue(audit.dspDropoutParts.isEmpty());
        assertTrue(audit.dspToneParts.size() <= 2);
    }
}
