package org.tonemutant.android;

import java.io.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Consumer;
import java.util.function.Predicate;

/** One serialized transaction at a time; the MIDI callback only feeds queues and observations. */
public final class MidiSession {
    public interface Transport { void send(byte[] packet) throws IOException; boolean connected(); }
    private final Transport transport;
    private final BlockingQueue<byte[]> replies=new ArrayBlockingQueue<>(512);
    private volatile boolean cancelled;
    public volatile Consumer<byte[]> incoming=p->{};
    public volatile Consumer<String> log=s->{};
    public final Protocol.Stream stream=new Protocol.Stream(this::receive);
    public MidiSession(Transport t){transport=t;}
    public void cancel(){cancelled=true;replies.clear();replies.offer(new byte[0]);}
    public void begin(){cancelled=false;replies.clear();}
    public void check() throws IOException {
        if(cancelled||Thread.currentThread().isInterrupted())throw new InterruptedIOException(I18n.t("Operación cancelada", "Operation cancelled"));
        if(!transport.connected())throw new IOException(I18n.t("Conecte los puertos MIDI de entrada y salida", "Connect the MIDI input and output ports"));
    }
    public void receive(byte[] p){
        if(p.length>0&&Protocol.u(p[0])>=248)return;
        log.accept("ENTRADA "+Protocol.hex(p));
        if(Protocol.casio(p)) {if(!replies.offer(p)){replies.poll();replies.offer(p);}}
        incoming.accept(p);
    }
    public void send(byte[] p)throws Exception{check();transport.send(p);log.accept("SALIDA "+Protocol.hex(p));Thread.sleep(10);}
    private byte[] await(Predicate<byte[]> match,long timeout)throws Exception {
        long end=System.nanoTime()+TimeUnit.MILLISECONDS.toNanos(timeout);
        while(true){check();long left=end-System.nanoTime();if(left<=0)throw new IOException(I18n.t("El teclado no respondió dentro del tiempo de espera", "The keyboard did not respond within the timeout"));
            byte[] p=replies.poll(Math.min(left,TimeUnit.MILLISECONDS.toNanos(100)),TimeUnit.NANOSECONDS);if(p!=null&&match.test(p))return p;}
    }
    public byte[] query(int category,int memory,int set,int block,int parameter,int length)throws Exception {
        replies.clear();send(Protocol.read(category,memory,set,block,parameter,length));
        byte[] p=await(a->a.length>=26&&a[5]==1&&Protocol.u(a[6])==category&&Protocol.u(a[7])==memory&&Protocol.number(a,8)==set&&
            Protocol.number(a,16)==block&&Protocol.number(a,18)==parameter&&Protocol.number(a,20)==0,1500);
        return Arrays.copyOfRange(p,24,p.length-1);
    }
    private void ack()throws Exception {await(p->p.length>=7&&(p[5]==10),4000);}
    private void ack(int set)throws Exception {await(p->target(p,3,1,set)&&p[5]==10,4000);}
    private boolean target(byte[] p,int cat,int mem,int set){return p.length>=11&&Protocol.u(p[6])==cat&&Protocol.u(p[7])==mem&&Protocol.number(p,8)==set;}
    public byte[] download(int set)throws Exception {
        Protocol.range(set,99);ByteArrayOutputStream out=new ByteArrayOutputStream();
        replies.clear();send(Protocol.start(false));ack();
        send(Protocol.command(4,3,1,set));
        try {
            boolean done=false;
            for(int packets=0;!done;packets++) {
                if(packets>32)throw new IOException(I18n.t("Demasiados bloques en la transferencia TON", "Too many blocks in TON transfer"));
                byte[] p=await(a->target(a,3,1,set)&&(a[5]==5||a[5]==13),4000);
                if(p[5]==13){send(Protocol.command(10,3,1,set));done=true;break;}
                byte[] data=Protocol.bulkData(p);out.write(data);if(out.size()>456)throw new IOException(I18n.t("El tono recibido excede 456 bytes", "Received tone exceeds 456 bytes"));
                send(Protocol.command(10,3,1,set));
            }
            if(out.size()!=456)throw new IOException(I18n.f("Tono incompleto: %d de 456 bytes", "Incomplete tone: %d of 456 bytes", out.size()));
            return out.toByteArray();
        }finally{if(transport.connected()){try{transport.send(Protocol.command(14,3,1,set));}catch(IOException ignored){}}}
    }
    public void upload(int set,byte[] raw)throws Exception {
        Protocol.range(set,99);if(raw.length!=456)throw new IllegalArgumentException(I18n.t("Longitud de tono inválida", "Invalid tone length"));
        replies.clear();send(Protocol.start(true));ack();
        try {
            for(int offset=0;offset<raw.length;offset+=128){replies.clear();send(Protocol.bulk(3,1,set,Arrays.copyOfRange(raw,offset,Math.min(offset+128,raw.length))));ack(set);}
            send(Protocol.command(13,3,1,set));Thread.sleep(300);
        }finally{if(transport.connected()){try{transport.send(Protocol.command(14,3,1,set));}catch(IOException ignored){}}}
    }
    public byte[] downloadRhythm(int slot)throws Exception {
        Protocol.range(slot,9);ByteArrayOutputStream out=new ByteArrayOutputStream();
        replies.clear();send(Protocol.start(false));ack();
        send(Protocol.command(4,30,1,slot));
        try {
            for(int packets=0;;packets++) {
                if(packets>520)throw new IOException(I18n.t("Demasiados bloques en la transferencia de ritmo", "Too many blocks in rhythm transfer"));
                byte[] p=await(a->target(a,30,1,slot)&&(a[5]==5||a[5]==13),4000);
                if(p[5]==13){send(Protocol.command(10,30,1,slot));break;}
                byte[] data=Protocol.bulkData(p);out.write(data);
                if(out.size()>CtxCatalog.MAX_AC7_BYTES)throw new IOException(I18n.t("El ritmo recibido excede 64 KB", "Received rhythm exceeds 64 KB"));
                send(Protocol.command(10,30,1,slot));
            }
            byte[] res=out.toByteArray();
            if(res.length<4||res[0]!='A'||res[1]!='C'||res[2]!='0'||res[3]!='7')throw new IOException(I18n.t("El ritmo recibido no tiene cabecera AC07 válida", "Received rhythm does not have a valid AC07 header"));
            return res;
        }finally{if(transport.connected()){try{transport.send(Protocol.command(14,30,1,slot));}catch(IOException ignored){}}}
    }
    public void uploadRhythm(int slot,byte[] ac7Bytes)throws Exception {
        Protocol.range(slot,9);
        if(ac7Bytes==null||ac7Bytes.length<4||ac7Bytes[0]!='A'||ac7Bytes[1]!='C'||ac7Bytes[2]!='0'||ac7Bytes[3]!='7')
            throw new IllegalArgumentException(I18n.t("El archivo no es un ritmo AC07 válido", "File is not a valid AC07 rhythm"));
        if(ac7Bytes.length>CtxCatalog.MAX_AC7_BYTES)
            throw new IllegalArgumentException(I18n.t("El ritmo AC7 excede 64 KB", "AC7 rhythm exceeds 64 KB"));
        replies.clear();send(Protocol.start(true));ack();
        try {
            for(int offset=0;offset<ac7Bytes.length;offset+=128){
                replies.clear();
                send(Protocol.bulk(30,1,slot,Arrays.copyOfRange(ac7Bytes,offset,Math.min(offset+128,ac7Bytes.length))));
                await(p->target(p,30,1,slot)&&p[5]==10,4000);
            }
            send(Protocol.command(13,30,1,slot));Thread.sleep(300);
        }finally{if(transport.connected()){try{transport.send(Protocol.command(14,30,1,slot));}catch(IOException ignored){}}}
    }
    public byte[] readCurrent(String name,Consumer<String> progress)throws Exception {
        // Cache within this transaction only. Export cannot reuse old captures as current readings.
        Map<String,byte[]> cache=new HashMap<>();
        return ToneAssembler.assemble((parameter,block)->{
            String key=parameter+":"+block;byte[] data=cache.get(key);
            if(data==null){progress.accept(I18n.f("Leyendo TON: parámetro %d, bloque %d", "Reading TON: parameter %d, block %d", parameter, block));data=query(3,3,0,block,parameter,parameter==87?15:1);cache.put(key,data);}
            return data;
        },name);
    }
}
