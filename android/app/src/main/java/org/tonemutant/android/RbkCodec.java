package org.tonemutant.android;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Pure-Java Casio CT-X Registration Bank (.RBK) reader, editor, and writer with CRC-32 verification. */
public final class RbkCodec {
    public static final int ATOM_PATCH = 0x10;
    public static final int ATOM_VOLUME = 0x11;
    public static final int ATOM_PAN = 0x12;

    public static final class Slot {
        public final int index;
        public final int fileVersion;
        public byte[] data;
        public Slot(int index, int fileVersion, byte[] data) {
            this.index = index; this.fileVersion = fileVersion; this.data = data;
        }
        private int findAtomValue(int atomType) {
            int i = 0;
            while (i + 1 < data.length) {
                int t = data[i] & 0xFF;
                if (t == 0xFF) break;
                int ln = data[i + 1] & 0xFF;
                if (t == atomType) return i + 2;
                i += 2 + ln;
            }
            return -1;
        }
        public int[] getVolumes() {
            int o = findAtomValue(ATOM_VOLUME);
            if (o < 0 || o + 3 > data.length) return new int[]{100, 100, 100};
            return new int[]{data[o] & 0xFF, data[o + 1] & 0xFF, data[o + 2] & 0xFF};
        }
        public void setVolumes(int u1, int u2, int l) {
            int o = findAtomValue(ATOM_VOLUME);
            if (o < 0 || o + 3 > data.length) return;
            data[o] = clamp(u1); data[o + 1] = clamp(u2); data[o + 2] = clamp(l);
        }
        public int[] getPans() {
            int o = findAtomValue(ATOM_PAN);
            if (o < 0 || o + 3 > data.length) return new int[]{64, 64, 64};
            return new int[]{data[o] & 0xFF, data[o + 1] & 0xFF, data[o + 2] & 0xFF};
        }
        public void setPans(int u1, int u2, int l) {
            int o = findAtomValue(ATOM_PAN);
            if (o < 0 || o + 3 > data.length) return;
            data[o] = clamp(u1); data[o + 1] = clamp(u2); data[o + 2] = clamp(l);
        }
        /** Returns [u1Prog, u1Bank, u2Prog, u2Bank, lProg, lBank]. */
        public int[] getPatches() {
            int o = findAtomValue(ATOM_PATCH);
            if (o < 0 || o + 6 > data.length) return new int[]{0, 0, 0, 0, 0, 0};
            return new int[]{
                data[o] & 0xFF, data[o + 1] & 0xFF,
                data[o + 2] & 0xFF, data[o + 3] & 0xFF,
                data[o + 4] & 0xFF, data[o + 5] & 0xFF
            };
        }
        private static byte clamp(int v) { return (byte) Math.max(0, Math.min(127, v)); }
    }

    public static final class RbkBank {
        public final String keyboard;
        public final int fileVersion;
        public final List<Slot> slots = new ArrayList<>();
        public RbkBank(String keyboard, int fileVersion) {
            this.keyboard = keyboard; this.fileVersion = fileVersion;
        }
        public String toneModel() {
            return ("CT-X3000".equals(keyboard) || "CT-X5000".equals(keyboard))
                ? CtxCatalog.MODEL_3000_5000 : CtxCatalog.MODEL_700_800;
        }
    }

    public static RbkBank parse(byte[] file) {
        if (file == null || file.length < 24) throw new IllegalArgumentException("Archivo RBK demasiado corto");
        String kb = new String(file, 0, 16, StandardCharsets.US_ASCII).replace("\0", "").trim();
        String tag = new String(file, 16, 4, StandardCharsets.US_ASCII);
        if (!"RBKH".equals(tag)) throw new IllegalArgumentException("Cabecera RBKH inválida");
        ByteBuffer buf = ByteBuffer.wrap(file).order(ByteOrder.LITTLE_ENDIAN);
        int fv = buf.getInt(20);
        RbkBank bank = new RbkBank(kb, fv);
        int pos = 24, idx = 0;
        while (pos + 20 <= file.length) {
            String rt = new String(file, pos, 4, StandardCharsets.US_ASCII);
            if (!"REGH".equals(rt)) throw new IllegalArgumentException("Se esperaba bloque REGH en offset " + pos);
            int rfv = buf.getInt(pos + 4);
            long expectedCrc = Integer.toUnsignedLong(buf.getInt(pos + 8));
            int len = buf.getInt(pos + 12);
            if (len < 0 || pos + 16 + len + 4 > file.length) throw new IllegalArgumentException("Bloque REGH truncado");
            byte[] regData = Arrays.copyOfRange(file, pos + 16, pos + 16 + len);
            long actualCrc = Protocol.crc(regData);
            if (actualCrc != expectedCrc) throw new IllegalArgumentException("CRC-32 incorrecto en ranura RBK " + (idx + 1));
            String eoda = new String(file, pos + 16 + len, 4, StandardCharsets.US_ASCII);
            if (!"EODA".equals(eoda)) throw new IllegalArgumentException("Falta terminador EODA en ranura RBK " + (idx + 1));
            bank.slots.add(new Slot(idx++, rfv, regData));
            pos += 16 + len + 4;
        }
        return bank;
    }

    public static byte[] build(RbkBank bank) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] kb = new byte[16];
        byte[] ascii = bank.keyboard.getBytes(StandardCharsets.US_ASCII);
        System.arraycopy(ascii, 0, kb, 0, Math.min(16, ascii.length));
        out.write(kb, 0, 16);
        byte[] rbkh = "RBKH".getBytes(StandardCharsets.US_ASCII);
        out.write(rbkh, 0, 4);
        byte[] fv = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(bank.fileVersion).array();
        out.write(fv, 0, 4);
        byte[] regh = "REGH".getBytes(StandardCharsets.US_ASCII);
        byte[] eoda = "EODA".getBytes(StandardCharsets.US_ASCII);
        for (Slot s : bank.slots) {
            out.write(regh, 0, 4);
            byte[] hdr = ByteBuffer.allocate(12).order(ByteOrder.LITTLE_ENDIAN)
                .putInt(s.fileVersion)
                .putInt((int) Protocol.crc(s.data))
                .putInt(s.data.length)
                .array();
            out.write(hdr, 0, 12);
            out.write(s.data, 0, s.data.length);
            out.write(eoda, 0, 4);
        }
        return out.toByteArray();
    }
}
