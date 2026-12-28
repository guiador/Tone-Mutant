package org.tonemutant.android;

import org.json.*;
import java.io.*;
import java.text.SimpleDateFormat;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Consumer;

/** Platform-independent controller. All MIDI operations are serialized by the application worker. */
public final class Engine {
    public final Catalog catalog;
    public volatile ToneState state;
    public final MidiSession midi;
    public volatile boolean experimental=false;
    public volatile Consumer<String> progress=s->{};
    public volatile Runnable changed=()->{};
    public final Map<Integer,String> userNames=new ConcurrentHashMap<>();
    private final int[] banks=new int[16];
    public volatile Runnable autoSync=()->{};
    private volatile long suppressAutoSyncUntil=0;
    private volatile ToneState undoSnapshot;

    public Engine(Catalog catalog,MidiSession session){this.catalog=catalog;this.midi=session;state=new ToneState(catalog);session.incoming=this::receive;}
    public synchronized void model(String model){state.setModel(model);experimental=false;userNames.clear();undoSnapshot=null;changed.run();}
    public boolean canUndo(){return undoSnapshot!=null;}
    public synchronized void receive(byte[] p) {
        try {
            if(!Protocol.casio(p)) {
                if(p.length==3&&(Protocol.u(p[0])&240)==176&&p[1]==0)banks[Protocol.u(p[0])&15]=Protocol.u(p[2]);
                if(p.length==2&&(Protocol.u(p[0])&240)==192){int channel=Protocol.u(p[0])&15;
                    if(channel==0)for(Catalog.Instrument instrument:catalog.instruments(state.model))if(instrument.bank==banks[0]&&instrument.program==Protocol.u(p[1])){state.parent=instrument;state.name=instrument.name;break;}
                    if(channel<=3){if(System.nanoTime()>=suppressAutoSyncUntil)autoSync.run();changed.run();}
                }return;
            }
            if(p.length<26||p[5]!=1)return;
            int category=Protocol.u(p[6]),memory=Protocol.u(p[7]),set=Protocol.number(p,8),block=Protocol.number(p,16),number=Protocol.number(p,18);
            if(Protocol.number(p,20)!=0)return;byte[] data=Arrays.copyOfRange(p,24,p.length-1);
            if(category==3&&memory==1&&number==0&&set<100){userNames.put(set+801,new String(data,java.nio.charset.StandardCharsets.US_ASCII).replaceAll("[^\\x20-\\x7E]","").trim());changed.run();return;}
            if(memory!=3||set!=0)return;
            if(category==2&&block<4) {
                if(number==234&&data.length==1){state.volumes[block]=Protocol.u(data[0]);state.volumeKnown[block]=true;}
                if(number==237&&data.length==1){state.pans[block]=Protocol.u(data[0])-64;state.panKnown[block]=true;}
                if(number==228&&data.length==2){int id=Protocol.number(data,0);id=id>=820?id-19:id+1;state.tones[block]=id;state.toneKnown[block]=true;
                    if(block==0)for(Catalog.Instrument i:catalog.instruments(state.model))if(i.id==id){state.parent=i;break;}}
                changed.run();return;
            }
            if(category!=3)return;
            JSONObject observation=new JSONObject().put("parameter",number).put("block",block).put("data",ints(data)).put("origin","lectura actual "+utc());
            state.observations.put(number+":"+block,observation);
            if(number==0&&block==0&&data.length==16)state.name=new String(data,java.nio.charset.StandardCharsets.US_ASCII).trim();
            for(Catalog.Param param:state.all())if(param.number==number&&param.block==block){
                int expected=catalog.shortNames.contains(param.name)?1:2;if(data.length!=expected)continue;
                int raw=param.type.equals("SPECIAL_ATK_REL_KNOB")?Protocol.u(data[0])+256*Protocol.u(data[1]):(int)Protocol.integer(data);
                if(param.name.equals("Sound A Timbre Type")||param.name.equals("Sound B Timbre Type"))raw/=2;
                int value=param.decode(raw,catalog);state.values.put(param.key(),param.clamp(value,state.model));state.known.add(param.key());
            }
            if(block<4) {
                ToneState.Dsp d=state.dsp[block];
                if(number==85&&data.length==2){int id=Protocol.number(data,0);if(id!=d.id){d.select(catalog.effect(id),state.model);d.id=id;}d.known=true;}
                if(number==86&&data.length==1)d.bypass=data[0]!=0;
                if(number==87&&data.length>=14&&data.length<=15) {
                    d.raw=Arrays.copyOf(data,14);d.parametersKnown=true;Catalog.Effect effect=catalog.effect(d.id);
                    if(effect!=null)for(int i=0;i<effect.parameters.size();i++){Catalog.Param param=effect.parameters.get(i);
                        int v=param.type.equals("SPECIAL_DELAY_KNOB")?100*Protocol.u(data[12])+Protocol.u(data[13]):param.decode(Protocol.u(data[i]),catalog);
                        d.values.put(param.name,param.clamp(v,state.model));}
                }
            }
            changed.run();
        }catch(Exception error){midi.log.accept(I18n.f("Respuesta ignorada: %s", "Ignored reply: %s", error.getMessage()));}
    }
    public static String utc(){SimpleDateFormat f=new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'",Locale.ROOT);f.setTimeZone(TimeZone.getTimeZone("UTC"));return f.format(new Date());}
    public static JSONArray ints(byte[] a){JSONArray j=new JSONArray();for(byte b:a)j.put(Protocol.u(b));return j;}
    public void sync()throws Exception {
        midi.check();
        int failures=0;List<int[]> queries=new ArrayList<>();queries.add(new int[]{3,0,0,16});
        synchronized(this){state.known.clear();Arrays.fill(state.volumeKnown,false);Arrays.fill(state.panKnown,false);Arrays.fill(state.toneKnown,false);for(ToneState.Dsp d:state.dsp)d.known=false;}
        for(Catalog.Param p:state.all())queries.add(new int[]{3,p.block,p.number,1});
        for(int b=0;b<4;b++){queries.add(new int[]{3,b,85,1});queries.add(new int[]{3,b,86,1});queries.add(new int[]{3,b,87,14});queries.add(new int[]{2,b,234,1});queries.add(new int[]{2,b,237,1});queries.add(new int[]{2,b,228,1});}
        for(int i=0;i<queries.size();i++){int[] q=queries.get(i);progress.accept(I18n.f("Sincronizando %d de %d", "Syncing %d of %d", i+1, queries.size()));
            try{byte[] reply=midi.query(q[0],3,0,q[1],q[2],q[3]);int expected=q[2]==0?16:q[2]==85||q[2]==228?2:q[2]==87?14:1;
                if(q[0]==3&&q[2]!=0&&q[2]!=85&&q[2]!=86&&q[2]!=87)for(Catalog.Param p:state.all())if(p.number==q[2]&&p.block==q[1])expected=catalog.shortNames.contains(p.name)?1:2;
                if(reply.length!=expected)throw new IOException(I18n.f("Longitud de respuesta inesperada: %d; se esperaban %d", "Unexpected reply length: %d; expected %d", reply.length, expected));
            }catch(InterruptedIOException e){throw e;}catch(IOException e){failures++;midi.log.accept(I18n.f("Consulta %d: %s", "Query %d: %s", q[2], e.getMessage()));if(failures>=5)throw new IOException(I18n.t("Cinco consultas fallidas. Revise puertos y conexión; no se completó la sincronización.", "Five queries failed. Check ports and connection; synchronization did not complete."));}}
        if(failures>0)throw new IOException(I18n.f("Sincronización parcial: %d consultas sin respuesta. Los controles indican qué valores no fueron leídos.", "Partial synchronization: %d unanswered queries. Controls indicate which values were not read.", failures));
    }
    public byte[] encoded(Catalog.Param p,int value){p.validate(value,state.model);int n=p.encode(value,catalog);
        if(p.name.equals("Sound A Timbre Type")||p.name.equals("Sound B Timbre Type"))n*=2;
        if(p.type.equals("SPECIAL_ATK_REL_KNOB"))return new byte[]{(byte)(n&255),(byte)(n>>8)};
        return catalog.shortNames.contains(p.name)?new byte[]{(byte)n}:Protocol.pair(n);
    }
    private void allow(Catalog.Param p,boolean advanced){if(advanced&&p.experimental()&&!experimental)throw new IllegalStateException(I18n.t("Habilite la edición experimental para este parámetro", "Enable experimental editing for this parameter"));}
    public void parameter(Catalog.Param p,int value,boolean advanced)throws Exception {
        allow(p,advanced);byte[] bytes=encoded(p,value);midi.send(Protocol.write(3,3,0,p.block,p.number,1,bytes));
        synchronized(this){state.values.put(p.key(),value);state.known.remove(p.key());}changed.run();
    }
    public void select(int layer,int id,boolean calibration)throws Exception {
        Protocol.range(layer,3);int internal=calibration?id:id>800?id+19:id-1;Protocol.range(internal,16383);
        suppressAutoSyncUntil=System.nanoTime()+TimeUnit.MILLISECONDS.toNanos(1200);
        midi.send(Protocol.write(2,3,0,layer,228,1,Protocol.pair(internal)));
        synchronized(this){state.tones[layer]=id;state.toneKnown[layer]=false;if(layer==0){state.parent=null;if(!calibration)for(Catalog.Instrument i:catalog.instruments(state.model))if(i.id==id){state.parent=i;state.name=i.name;break;}}}
        if(layer==0){Thread.sleep(350);sync();}
        else{Thread.sleep(150);midi.query(2,3,0,layer,228,1);midi.query(2,3,0,layer,234,1);midi.query(2,3,0,layer,237,1);}
    }
    public void mixer(int layer,boolean pan,int value)throws Exception {
        Protocol.range(layer,3);if(pan){if(value< -64||value>63)throw new IllegalArgumentException(I18n.t("Panorámica fuera de rango", "Pan out of range"));}else Protocol.range(value,127);
        midi.send(Protocol.write(2,3,0,layer,pan?237:234,1,new byte[]{(byte)(pan?value+64:value)}));
        synchronized(this){if(pan){state.pans[layer]=value;state.panKnown[layer]=false;}else{state.volumes[layer]=value;state.volumeKnown[layer]=false;}}changed.run();
    }
    public void effect(int slot,int id)throws Exception {
        Protocol.range(slot,3);Catalog.Effect e=catalog.effect(id);if(id!=0&&e==null)throw new IllegalArgumentException(I18n.t("Efecto desconocido", "Unknown effect"));
        if(e!=null&&e.experimental()&&!experimental)throw new IllegalStateException(I18n.t("Habilite la edición experimental", "Enable experimental editing"));
        midi.send(Protocol.write(3,3,0,slot,86,1,new byte[]{(byte)(e==null?1:0)}));
        midi.send(Protocol.write(3,3,0,slot,85,1,Protocol.pair(e==null?16383:id)));
        synchronized(this){state.dsp[slot].select(e,state.model);}
        if(e==null)midi.send(Protocol.write(3,3,0,slot,87,14,new byte[14]));
        else {Thread.sleep(150);midi.query(3,3,0,slot,87,14);}changed.run();
    }
    public void bypass(int slot,boolean value)throws Exception {
        Protocol.range(slot,3);Catalog.Effect e=catalog.effect(state.dsp[slot].id);if(e!=null&&e.experimental()&&!experimental)throw new IllegalStateException(I18n.t("Habilite la edición experimental", "Enable experimental editing"));
        midi.send(Protocol.write(3,3,0,slot,86,1,new byte[]{(byte)(value?1:0)}));
        synchronized(this){state.dsp[slot].bypass=value;}changed.run();
    }
    public void dspParameter(int slot,Catalog.Param p,int value)throws Exception {
        Protocol.range(slot,3);p.validate(value,state.model);ToneState.Dsp d=state.dsp[slot];Catalog.Effect e=catalog.effect(d.id);
        if(e==null||!e.parameters.contains(p))throw new IllegalStateException(I18n.t("El efecto cambió; vuelva a abrir su panel", "Effect changed; reopen its panel"));
        if(e.experimental()&&!experimental)throw new IllegalStateException(I18n.t("Habilite la edición experimental", "Enable experimental editing"));
        if(d.raw==null)throw new IllegalStateException(I18n.t("Consulte los parámetros DSP antes de editar para conservar los demás bytes", "Query DSP parameters before editing to preserve remaining bytes"));
        byte[] data;synchronized(this){d.values.put(p.name,value);data=d.bytes(catalog,state.model);d.parametersKnown=false;}
        midi.send(Protocol.write(3,3,0,slot,87,14,data));changed.run();
    }
    public void applyJson(ToneState imported,boolean useCurrentParent)throws Exception {applyJsonInternal(imported,useCurrentParent,true);}
    private void applyJsonInternal(ToneState imported,boolean useCurrentParent,boolean recordUndo)throws Exception {
        if(!imported.model.equals(state.model))throw new IllegalArgumentException(I18n.f("Seleccione primero el modelo del archivo: %s", "Select the file model first: %s", imported.model));
        if(imported.containsExperimental()&&!experimental)throw new IllegalStateException(I18n.t("El archivo incluye efectos experimentales. Habilite su edición antes de aplicarlo.", "File includes experimental effects. Enable experimental editing before applying."));
        if(imported.parent==null&&!useCurrentParent)throw new IllegalStateException(I18n.t("El archivo no identifica un tono base disponible; elija aplicar al tono actual", "File does not identify an available parent tone; choose apply to current tone"));
        if(recordUndo){synchronized(this){undoSnapshot=state.copy();}}
        if(imported.parent!=null&&!useCurrentParent){suppressAutoSyncUntil=System.nanoTime()+TimeUnit.MILLISECONDS.toNanos(1200);midi.send(Protocol.write(2,3,0,0,228,1,Protocol.pair(imported.parent.id>800?imported.parent.id+19:imported.parent.id-1)));Thread.sleep(350);}
        synchronized(this){state.known.clear();for(ToneState.Dsp d:state.dsp)d.parametersKnown=false;}
        // Omitted fields of partial desktop JSON must not reset unrelated controls.
        for(Catalog.Param p:catalog.main)if(!imported.imported||imported.provided.contains(p.key()))midi.send(Protocol.write(3,3,0,p.block,p.number,1,encoded(p,imported.value(p))));
        int skipped=0;for(Catalog.Param p:catalog.advanced){if(imported.imported&&!imported.provided.contains(p.key()))continue;if(p.experimental()&&!experimental){skipped++;continue;}midi.send(Protocol.write(3,3,0,p.block,p.number,1,encoded(p,imported.value(p))));}
        for(int slot=0;slot<4;slot++){if(imported.imported&&!imported.providedDsp[slot])continue;ToneState.Dsp d=imported.dsp[slot];Catalog.Effect e=catalog.effect(d.id);
            byte[] dspBytes=d.bytes(catalog,state.model);
            midi.send(Protocol.write(3,3,0,slot,85,1,Protocol.pair(e==null?16383:e.id)));Thread.sleep(150);
            midi.send(Protocol.write(3,3,0,slot,87,14,dspBytes));
            midi.send(Protocol.write(3,3,0,slot,86,1,new byte[]{(byte)(d.bypass?1:0)}));
            d.raw=e==null?null:dspBytes.clone();}
        synchronized(this){ToneState previous=state;
            for(Catalog.Param p:previous.all())if((imported.imported&&!imported.provided.contains(p.key()))||(catalog.advanced.contains(p)&&p.experimental()&&!experimental))imported.values.put(p.key(),previous.value(p));
            for(int slot=0;slot<4;slot++)if(imported.imported&&!imported.providedDsp[slot])imported.dsp[slot]=previous.dsp[slot];
            if(useCurrentParent)imported.parent=previous.parent;if(imported.imported&&!imported.nameProvided)imported.name=previous.name;
            imported.observations.putAll(previous.observations);state=imported;}
        progress.accept(skipped==0?I18n.t("JSON aplicado","JSON applied"):I18n.f("JSON aplicado; %d controles experimentales se conservaron sin escribir", "JSON applied; %d experimental controls kept unwritten", skipped));changed.run();
    }
    public void undo()throws Exception {
        ToneState target=undoSnapshot;
        if(target==null)throw new IllegalStateException(I18n.t("No hay estado anterior para deshacer", "No previous state to undo"));
        ToneState restore=target.copy();
        restore.imported=false;
        ToneState current;
        synchronized(this){current=state.copy();}
        boolean sameParent=restore.parent==null||(state.parent!=null&&restore.parent.id==state.parent.id);
        applyJsonInternal(restore,sameParent,false);
        undoSnapshot=current;
        progress.accept(I18n.t("Estado anterior restaurado (puede volver a alternar)", "Previous state restored (you can toggle again)"));
    }
    public void randomMain()throws Exception {randomMainInternal(true);}
    private void randomMainInternal(boolean recordUndo)throws Exception {
        if(recordUndo){midi.check();synchronized(this){undoSnapshot=state.copy();}}
        Random r=new Random();for(Catalog.Param p:catalog.main){int value=p.min(state.model)+r.nextInt(p.max(state.model)-p.min(state.model)+1);parameter(p,value,false);}
    }
    public void randomDsp(int slot)throws Exception {randomDspInternal(slot,true);}
    private void randomDspInternal(int slot,boolean recordUndo)throws Exception {
        ToneState.Dsp d=state.dsp[slot];Catalog.Effect e=catalog.effect(d.id);if(e==null)throw new IllegalStateException(I18n.t("Seleccione un efecto", "Select an effect"));
        if(e.experimental()&&!experimental)throw new IllegalStateException(I18n.t("Habilite edición experimental", "Enable experimental editing"));
        if(d.raw==null)throw new IllegalStateException(I18n.t("Consulte los parámetros DSP antes de aleatorizar", "Query DSP parameters before randomizing"));
        if(recordUndo){midi.check();synchronized(this){undoSnapshot=state.copy();}}
        byte[] data;synchronized(this){Random r=new Random();for(Catalog.Param p:e.parameters)d.values.put(p.name,p.min(state.model)+r.nextInt(p.max(state.model)-p.min(state.model)+1));data=d.bytes(catalog,state.model);d.parametersKnown=false;}
        midi.send(Protocol.write(3,3,0,slot,87,14,data));changed.run();
    }
    public void randomTone()throws Exception {
        midi.check();
        synchronized(this){undoSnapshot=state.copy();}
        randomMainInternal(false);List<Catalog.Effect> candidates=new ArrayList<>();for(Catalog.Effect e:catalog.effects)if(!e.experimental())candidates.add(e);
        Random r=new Random();Catalog.Effect first=candidates.get(r.nextInt(candidates.size()));effect(0,first.id);randomDspInternal(0,false);
        Catalog.Effect second=candidates.get(r.nextInt(candidates.size()));
        if(first.name.equals("Distortion"))effect(1,0);else if(second.name.equals("Distortion")){effect(0,second.id);randomDspInternal(0,false);effect(1,0);}else{effect(1,second.id);randomDspInternal(1,false);}
    }
    public void requireMemory(){if(!catalog.hasMemory(state.model))throw new IllegalStateException(I18n.t("CT-X700/800 no tiene memoria de tonos de usuario", "CT-X700/800 has no user tone memory"));}
    private int index(int number){requireMemory();if(number<801||number>900)throw new IllegalArgumentException(I18n.t("Número de tono: 801 a 900", "Tone number: 801 to 900"));return number-801;}
    public void names()throws Exception {requireMemory();for(int n=0;n<100;n++){progress.accept(I18n.f("Leyendo nombre %d", "Reading name %d", n+801));midi.query(3,1,n,0,0,13);}}
    public byte[] download(int number)throws Exception{return midi.download(index(number));}
    public void upload(int number,byte[] raw)throws Exception{midi.upload(index(number),raw);userNames.remove(number);}
    public void rename(int number,String name)throws Exception {byte[] raw=download(number);Protocol.rename(raw,name);upload(number,raw);}
    public void copyMemory(int from,int to)throws Exception {index(from);index(to);if(from==to)throw new IllegalArgumentException(I18n.t("El origen y destino deben ser distintos", "Source and destination must be different"));byte[] original=download(from);upload(to,original);}
    public void swapMemory(int first,int second)throws Exception {
        index(first);index(second);if(first==second)throw new IllegalArgumentException(I18n.t("Seleccione posiciones distintas", "Select different slots"));
        // Download both BEFORE writing either one; callers can also make a ZIP backup.
        byte[] a=download(first),b=download(second);upload(first,b);
        try{upload(second,a);}catch(Exception error){throw new IOException(I18n.t("Se escribió la primera posición, pero no se completó el intercambio. No repita a ciegas; recupere la copia de seguridad y consulte el registro.", "The first slot was written, but the swap did not complete. Do not retry blindly; restore the backup and check the log."),error);}
    }
    public void moveMemory(int from,int to)throws Exception {
        index(from);index(to);if(from==to)return;
        Map<Integer,byte[]> originals=new LinkedHashMap<>();
        for(int n=Math.min(from,to);n<=Math.max(from,to);n++){progress.accept(I18n.f("Leyendo posición %d antes de mover", "Reading slot %d before moving", n));originals.put(n,download(n));}
        if(from<to)for(int n=from;n<to;n++)upload(n,originals.get(n+1));
        else for(int n=from;n>to;n--)upload(n,originals.get(n-1));
        upload(to,originals.get(from));
    }
    public void currentToMemory(int number,String name)throws Exception{index(number);byte[] raw=midi.readCurrent(name,progress);upload(number,raw);}
    public byte[] downloadRhythm(int slot)throws Exception{return midi.downloadRhythm(slot);}
    public Map<Integer,byte[]> downloadAllRhythms()throws Exception {
        Map<Integer,byte[]> out=new LinkedHashMap<>();
        for(int slot=0;slot<10;slot++){
            progress.accept(I18n.f("Leyendo ritmo %d de 10 (#%d)", "Reading rhythm %d of 10 (#%d)", slot+1, 196+slot));
            out.put(slot,midi.downloadRhythm(slot));
        }
        return out;
    }
    public File uploadRhythmVerified(int slot,byte[] ac7Bytes,File backupDir)throws Exception {
        Protocol.range(slot,9);
        File backupFile=null;
        if(backupDir!=null){
            if(!backupDir.exists())backupDir.mkdirs();
            progress.accept(I18n.f("Respaldando ranura #%d antes de subir", "Backing up slot #%d before upload", 196+slot));
            byte[] prev=midi.downloadRhythm(slot);
            String ts=new SimpleDateFormat("yyyyMMdd_HHmmss_SSS",Locale.ROOT).format(new Date());
            backupFile=new File(backupDir,"slot"+slot+"_"+ts+".AC7");
            try(FileOutputStream fos=new FileOutputStream(backupFile)){fos.write(prev);}
        }
        progress.accept(I18n.f("Subiendo ritmo a ranura #%d", "Uploading rhythm to slot #%d", 196+slot));
        midi.uploadRhythm(slot,ac7Bytes);
        progress.accept(I18n.f("Verificando lectura exacta de ranura #%d", "Verifying exact readback of slot #%d", 196+slot));
        byte[] readback=midi.downloadRhythm(slot);
        if(!Arrays.equals(ac7Bytes,readback))throw new IOException(I18n.f("La lectura posterior de la ranura #%d no coincide con el archivo enviado.", "Readback of slot #%d does not match uploaded bytes.", 196+slot));
        return backupFile;
    }
    public synchronized JSONObject snapshot()throws JSONException{return new JSONObject().put("format","ToneMutant experimental v1").put("created_utc",utc()).put("values",new JSONArray(new ArrayList<>(state.observations.values())));}
    public synchronized String compare(JSONObject file)throws JSONException {
        if(!file.optString("format").equals("ToneMutant experimental v1"))throw new IllegalArgumentException(I18n.t("El archivo no es una instantánea experimental", "The file is not an experimental snapshot"));
        JSONArray a=file.getJSONArray("values");StringBuilder result=new StringBuilder();
        for(int i=0;i<a.length();i++){JSONObject old=a.getJSONObject(i);String key=old.getInt("parameter")+":"+old.getInt("block");JSONObject current=state.observations.get(key);
            if(current!=null&&!Objects.equals(String.valueOf(old.opt("data")),String.valueOf(current.opt("data"))))result.append(I18n.t("Parámetro ", "Parameter ")).append(key).append(": ").append(old.opt("data")).append(" → ").append(current.opt("data")).append('\n');}
        return result.length()==0?I18n.t("No hay diferencias con la instantánea.", "No differences from the snapshot."):result.toString();
    }
    public synchronized void loadCapture(String json)throws JSONException {
        JSONArray a=new JSONObject(json).getJSONArray("requests");for(int i=0;i<a.length();i++){JSONObject entry=a.getJSONObject(i),reply=entry.optJSONObject("reply");int parameter=entry.getInt("parameter"),block=entry.optInt("block",0);
            state.observations.put(parameter+":"+block,new JSONObject().put("parameter",parameter).put("block",block).put("data",reply==null?JSONObject.NULL:reply.getJSONArray("data")).put("origin","captura histórica del 19/10/2026; no es una lectura actual"));}
    }
}
