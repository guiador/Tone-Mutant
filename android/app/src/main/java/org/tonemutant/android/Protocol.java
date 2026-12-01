package org.tonemutant.android;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.function.Consumer;
import java.util.zip.CRC32;

/** Casio CT-X byte protocol. Port of services/midi_service.py and TyrantMidiService.
 * The original Tone Tyrant/ac7maker attribution and licenses accompany the app. */
public final class Protocol {
    private Protocol() {}
    public static int u(byte b) { return b & 255; }
    public static void range(long n, long max) { if (n < 0 || n > max) throw new IllegalArgumentException(I18n.f("Valor fuera de rango: %d", "Value out of range: %d", n)); }
    public static byte[] pair(int n) { range(n, 16383); return new byte[]{(byte)(n & 127), (byte)(n >> 7)}; }
    public static int number(byte[] a, int offset) { return u(a[offset]) + 128 * u(a[offset + 1]); }
    public static long integer(byte[] a) {
        if (a.length < 1 || a.length > 5) throw new IllegalArgumentException(I18n.t("Longitud numérica inválida", "Invalid numeric length"));
        long n = 0;
        for (int i = 0; i < a.length; i++) { range(u(a[i]), i == 4 ? 15 : 127); n |= (long)u(a[i]) << (7 * i); }
        return n;
    }
    public static byte[] join(byte[]... parts) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (byte[] p : parts) out.write(p, 0, p.length);
        return out.toByteArray();
    }
    public static byte[] header(int command) { range(command, 127); return new byte[]{(byte)240, 68, 25, 1, 127, (byte)command}; }
    public static byte[] address(int command, int category, int memory, int set) {
        range(category, 127); range(memory, 127);
        return join(header(command), new byte[]{(byte)category, (byte)memory}, pair(set));
    }
    public static byte[] parameter(boolean tx, int category, int memory, int set, int block,
                                   int parameter, int index, int length, byte[] data) {
        if (length < 1 || length > 16384) throw new IllegalArgumentException(I18n.t("Longitud de consulta inválida", "Invalid query length"));
        if (tx) for (byte b : data) range(u(b), 127);
        return join(address(tx ? 1 : 0, category, memory, set), new byte[6], pair(block), pair(parameter),
                pair(index), pair(length - 1), tx ? data : new byte[0], new byte[]{(byte)247});
    }
    public static byte[] read(int category, int memory, int set, int block, int parameter, int length) {
        return parameter(false, category, memory, set, block, parameter, 0, length, new byte[0]);
    }
    public static byte[] write(int category, int memory, int set, int block, int parameter, int length, byte[] data) {
        return parameter(true, category, memory, set, block, parameter, 0, length, data);
    }
    public static byte[] command(int cmd, int category, int memory, int set) {
        return join(address(cmd, category, memory, set), new byte[]{(byte)247});
    }
    public static byte[] start(boolean upload) { return join(header(8), new byte[]{(byte)(upload ? 3 : 2), (byte)247}); }
    public static byte[] packed(byte[] raw) {
        ByteArrayOutputStream out = new ByteArrayOutputStream(); int bits = 0, value = 0;
        for (byte b : raw) {
            value |= u(b) << bits; bits += 8;
            while (bits >= 7) { out.write(value & 127); value >>>= 7; bits -= 7; }
        }
        if (bits > 0) out.write(value);
        return out.toByteArray();
    }
    public static byte[] unpacked(byte[] midi) {
        ByteArrayOutputStream out = new ByteArrayOutputStream(); int bits = 0, value = 0;
        for (byte b : midi) {
            range(u(b), 127); value |= u(b) << bits; bits += 7;
            if (bits >= 8) { out.write(value & 255); value >>>= 8; bits -= 8; }
        }
        if (value != 0) throw new IllegalArgumentException(I18n.t("Datos MIDI empaquetados incompletos", "Incomplete packed MIDI data"));
        return out.toByteArray();
    }
    public static long crc(byte[] data) { CRC32 crc = new CRC32(); crc.update(data); return crc.getValue(); }
    public static byte[] bulk(int category, int memory, int set, byte[] data) {
        if (data.length < 1 || data.length > 128) throw new IllegalArgumentException(I18n.t("Bloque bulk inválido", "Invalid bulk block"));
        byte[] prefix = join(address(5, category, memory, set), pair(data.length), packed(data));
        byte[] checksum = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt((int)crc(Arrays.copyOfRange(prefix, 1, prefix.length))).array();
        return join(prefix, packed(checksum), new byte[]{(byte)247});
    }
    public static boolean casio(byte[] p) {
        if (p.length < 7 || u(p[0]) != 240 || u(p[p.length-1]) != 247 || p[1] != 68 || p[2] != 25 || p[3] != 1 || p[4] != 127) return false;
        for (int i = 1; i < p.length - 1; i++) if (u(p[i]) > 127) return false;
        return true;
    }
    public static byte[] bulkData(byte[] packet) {
        if (!casio(packet) || packet.length < 19 || packet[5] != 5) throw new IllegalArgumentException(I18n.t("Paquete bulk inválido", "Invalid bulk packet"));
        long expected = integer(Arrays.copyOfRange(packet, packet.length - 6, packet.length - 1));
        if (expected != crc(Arrays.copyOfRange(packet, 1, packet.length - 6))) throw new IllegalArgumentException(I18n.t("CRC MIDI incorrecto", "Incorrect MIDI CRC"));
        byte[] data = unpacked(Arrays.copyOfRange(packet, 12, packet.length - 6));
        if (data.length != number(packet, 10) || data.length > 128) throw new IllegalArgumentException(I18n.t("Longitud bulk incorrecta", "Incorrect bulk length"));
        return data;
    }
    public static byte[] wrap(byte[] raw) {
        if (raw.length != 456) throw new IllegalArgumentException(I18n.t("El tono debe contener 456 bytes", "Tone must contain 456 bytes"));
        return join("CT-X3000".getBytes(StandardCharsets.US_ASCII), new byte[8], "TONH".getBytes(StandardCharsets.US_ASCII),
                ByteBuffer.allocate(12).order(ByteOrder.LITTLE_ENDIAN).putInt(0).putInt((int)crc(raw)).putInt(raw.length).array(), raw,
                "EODA".getBytes(StandardCharsets.US_ASCII));
    }
    public static byte[] unwrap(byte[] file) {
        if (file.length != 492 || !new String(file,0,4,StandardCharsets.US_ASCII).equals("CT-X") ||
                !new String(file,16,4,StandardCharsets.US_ASCII).equals("TONH") ||
                !new String(file,488,4,StandardCharsets.US_ASCII).equals("EODA")) throw new IllegalArgumentException(I18n.t("Archivo TON inválido", "Invalid TON file"));
        ByteBuffer b = ByteBuffer.wrap(file).order(ByteOrder.LITTLE_ENDIAN);
        byte[] raw = Arrays.copyOfRange(file,32,488);
        if (b.getInt(28) != 456 || Integer.toUnsignedLong(b.getInt(24)) != crc(raw)) throw new IllegalArgumentException(I18n.t("Longitud o CRC del TON incorrecto", "Incorrect TON length or CRC"));
        return raw;
    }
    public static void rename(byte[] raw, String name) {
        if (raw.length != 456 || name == null || name.length() > 8 || !name.matches("[\\x20-\\x7E]*"))
            throw new IllegalArgumentException(I18n.t("Use hasta 8 caracteres ASCII imprimibles para el nombre TON", "Use up to 8 printable ASCII characters for the TON name"));
        Arrays.fill(raw, 422, 438, (byte)32);
        byte[] text = name.getBytes(StandardCharsets.US_ASCII); System.arraycopy(text,0,raw,422,text.length); raw[430] = 0;
    }
    public static String hex(byte[] data) { StringBuilder s = new StringBuilder(); for (byte b : data) { if (s.length()>0) s.append(' '); s.append(String.format(java.util.Locale.ROOT,"%02X",u(b))); } return s.toString(); }
    public static byte[] parseHex(String text) {
        String s = text.replaceAll("\\s+", "");
        if (s.isEmpty() || s.length() > 131072 || s.length()%2 != 0 || !s.matches("[0-9a-fA-F]+")) throw new IllegalArgumentException(I18n.t("Introduzca bytes hexadecimales completos", "Enter complete hexadecimal bytes"));
        byte[] a = new byte[s.length()/2]; for (int i=0;i<a.length;i++) a[i]=(byte)Integer.parseInt(s.substring(i*2,i*2+2),16); return a;
    }
    public static int blocks(int p) {
        if (p>=117 && p<=122) return 2;
        if (p>=85 && p<=87) return 4;
        if ((p>=10&&p<=13)||(p>=17&&p<=20)||(p>=30&&p<=33)||(p>=37&&p<=40)) return 7;
        if ((p>=6&&p<=7)||(p>=26&&p<=27)) return 3;
        return 1;
    }
    /** Streaming MIDI parser: fragmentation, running status, real-time interleaving and bounded SysEx. */
    public static final class Stream {
        private final Consumer<byte[]> sink; private final ByteArrayOutputStream sysex = new ByteArrayOutputStream();
        private boolean inSysex; private int running, status, needed, have; private final byte[] shortMessage = new byte[3];
        public Stream(Consumer<byte[]> sink) { this.sink = sink; }
        public synchronized void reset() { sysex.reset(); inSysex=false; running=status=needed=have=0; }
        public synchronized void accept(byte[] a, int offset, int count) {
            if (offset < 0 || count < 0 || offset > a.length-count) throw new IllegalArgumentException(I18n.t("Fragmento MIDI inválido", "Invalid MIDI fragment"));
            for (int i=offset;i<offset+count;i++) {
                int n=u(a[i]); if(n>=248) { sink.accept(new byte[]{a[i]}); continue; }
                if(n==240) { sysex.reset(); sysex.write(n); inSysex=true; running=status=needed=have=0; continue; }
                if(inSysex) {
                    if(n==247) { sysex.write(n); sink.accept(sysex.toByteArray()); sysex.reset(); inSysex=false; continue; }
                    if(n>=128 || sysex.size()>=65536) { sysex.reset(); inSysex=false; } else { sysex.write(n); continue; }
                }
                if(n>=128) {
                    status=n; have=0; running=n<240?n:0;
                    needed = n<240 ? ((n&240)==192 || (n&240)==208 ? 1:2) : n==241||n==243?1:n==242?2:0;
                    shortMessage[0]=(byte)n; if(needed==0) { sink.accept(new byte[]{(byte)n}); status=0; } continue;
                }
                if(status==0 && running!=0) { status=running; shortMessage[0]=(byte)status; needed=(status&240)==192||(status&240)==208?1:2; have=0; }
                if(status==0) continue;
                shortMessage[++have]=(byte)n;
                if(have==needed) { sink.accept(Arrays.copyOf(shortMessage,needed+1)); status=0; have=0; }
            }
        }
    }
}
