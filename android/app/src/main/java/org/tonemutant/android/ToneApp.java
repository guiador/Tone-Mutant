package org.tonemutant.android;

import android.app.Application;
import android.content.SharedPreferences;
import android.os.*;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

/** Owns transactions across activity recreation. No Activity, View or reader is retained. */
public final class ToneApp extends Application {
    private static final String PREFS = "tone_mutant";
    private static final String KEY_LANGUAGE = "language";
    private static final String KEY_LIVE_SEND = "live_send";
    private static final String KEY_IN_PORT = "in_port";
    private static final String KEY_OUT_PORT = "out_port";

    public AndroidMidi transport;public Engine engine;public MidiSession session;
    public ToneLibrary library;
    public CtxCatalog ctxCatalog;
    public final Handler main=new Handler(Looper.getMainLooper());
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    public final AtomicBoolean busy=new AtomicBoolean();
    public volatile String status="",job="";
    public volatile boolean liveSend=false;
    public volatile String lastInPort="",lastOutPort="";
    public volatile int deviceGeneration=0;
    public volatile Runnable listener;
    public volatile byte[] output;
    public volatile String outputName="tono.json",outputMime="application/json",comparison="";
    public volatile ToneState imported;
    public volatile java.util.Map<Integer,byte[]> memoryImport;
    public volatile String memoryImportModel;
    public volatile Ac7Codec.Ac7 loadedAc7;
    public volatile String loadedAc7Name="";
    public volatile RbkCodec.RbkBank loadedRbk;
    public volatile String loadedRbkName="";
    public volatile byte[] loadedStyBytes;
    public volatile String loadedStyName="";
    public volatile byte[] loadedTemplateBytes;
    public volatile String loadedTemplateName="";
    public volatile byte[] loadedMergeAc7Bytes;
    public volatile String loadedMergeAc7Name="";
    public volatile java.util.Map<Integer,byte[]> usbRhythms=new java.util.LinkedHashMap<>();
    public volatile String lastStudioLog="";
    private final StringBuilder log=new StringBuilder();
    private boolean notifyQueued;
    private volatile long lastProgressNotifyMs=0;
    private SharedPreferences prefs;
    private final Runnable autoRead=()->{if(busy.get()){main.postDelayed(this.autoReadAgain,500);return;}run(I18n.t("Sincronización automática","Auto sync"),()->engine.sync());};
    private final Runnable autoReadAgain=()->scheduleAutoRead();
    public interface Work {void run()throws Exception;}
    @Override public void onCreate(){super.onCreate();try{
        prefs=getSharedPreferences(PREFS,MODE_PRIVATE);
        I18n.setMode(prefs.getString(KEY_LANGUAGE,I18n.MODE_AUTO));
        liveSend=prefs.getBoolean(KEY_LIVE_SEND,false);
        lastInPort=prefs.getString(KEY_IN_PORT,"");
        lastOutPort=prefs.getString(KEY_OUT_PORT,"");
        status=I18n.t("Sin conexión MIDI. Puede revisar los controles y abrir archivos.","No MIDI connection. You can inspect controls and open files.");
        library=new ToneLibrary(new File(getFilesDir(),"library"));
        Catalog catalog=new Catalog(asset("catalog.json"));
        ctxCatalog=new CtxCatalog(
            catalog,
            optionalAsset("ctx800_tone_catalog.json"),
            optionalAsset("ac7editor_remap.txt"),
            optionalAsset("maps/yamaha-xg-ctx.json"),
            optionalAsset("maps/twokit-std-latin.json"),
            optionalAsset("forced_stereo_tones.json"),
            optionalAsset("yamaha_psr_ctx_voices.json"),
            optionalAsset("ctx_effect_profiles.json")
        );
        ctxCatalog.registerDrumMapJson("yamaha-brush-ctx", optionalAsset("maps/yamaha-brush-ctx.json"));
        ctxCatalog.registerDrumMapJson("yamaha-elec-dance-ctx", optionalAsset("maps/yamaha-elec-dance-ctx.json"));
        ctxCatalog.registerDrumMapJson("yamaha-orch-ctx", optionalAsset("maps/yamaha-orch-ctx.json"));
        ctxCatalog.registerDrumMapJson("yamaha-latin-perc-ctx", optionalAsset("maps/yamaha-latin-perc-ctx.json"));
        transport=new AndroidMidi(this);session=new MidiSession(transport);transport.session=session;
        engine=new Engine(catalog,session);engine.loadCapture(asset("ctx800-survey.json"));engine.changed=this::notifyChanged;
        engine.progress=s->{status=s;long now=SystemClock.uptimeMillis();if(now-lastProgressNotifyMs>=1000L){lastProgressNotifyMs=now;notifyChanged();}};
        engine.autoSync=this::scheduleAutoRead;session.log=this::appendLog;
        transport.devicesChanged=()->{deviceGeneration++;notifyChanged();};
        transport.status=s->{status=s;if(!transport.connected()){synchronized(engine){engine.state.invalidate();}}appendLog(s);notifyChanged();};
        File draft=new File(getFilesDir(),"draft.json");if(draft.exists())try{engine.state=ToneState.fromJson(catalog,new JSONObject(new String(read(new FileInputStream(draft),2_000_000),StandardCharsets.UTF_8)),"CT-X700/800");engine.loadCapture(asset("ctx800-survey.json"));}catch(Exception e){appendLog(I18n.f("No se restauró el borrador: %s","Could not restore draft: %s",e.getMessage()));}
    }catch(Exception e){throw new IllegalStateException("Could not load Tone Mutant catalog",e);}}
    public void setLanguage(String mode){
        I18n.setMode(mode);
        if(prefs!=null)prefs.edit().putString(KEY_LANGUAGE,I18n.getMode()).apply();
        notifyChanged();
    }
    public void setLiveSend(boolean enabled){
        liveSend=enabled;
        if(prefs!=null)prefs.edit().putBoolean(KEY_LIVE_SEND,enabled).apply();
        notifyChanged();
    }
    public void savePorts(String inLabel,String outLabel){
        lastInPort=inLabel==null?"":inLabel;
        lastOutPort=outLabel==null?"":outLabel;
        if(prefs!=null)prefs.edit().putString(KEY_IN_PORT,lastInPort).putString(KEY_OUT_PORT,lastOutPort).apply();
    }
    private void scheduleAutoRead(){main.removeCallbacks(autoRead);main.removeCallbacks(autoReadAgain);main.postDelayed(autoRead,350);}
    public String asset(String name)throws IOException {return new String(read(getAssets().open(name),4_000_000),StandardCharsets.UTF_8);}
    private String optionalAsset(String name){try{return asset(name);}catch(IOException e){return "";}}
    public static byte[] read(InputStream input,int limit)throws IOException {if(input==null)throw new IOException(I18n.t("No se pudo abrir el archivo","Could not open file"));try(InputStream in=input;ByteArrayOutputStream out=new ByteArrayOutputStream()){byte[] buf=new byte[8192];int n;while((n=in.read(buf))!=-1){if(out.size()+n>limit)throw new IOException(I18n.t("Archivo demasiado grande","File is too large"));out.write(buf,0,n);}return out.toByteArray();}}
    public void run(String label,Work action){
        if(!busy.compareAndSet(false,true)){status=I18n.f("Hay una operación en curso: %s","Operation in progress: %s",job);notifyChanged();return;}
        job=label;status=label+"…";lastProgressNotifyMs=SystemClock.uptimeMillis();session.begin();notifyChanged();
        worker.execute(()->{try{action.run();if(status.endsWith("…")||status.startsWith("Sincronizando")||status.startsWith("Syncing")||status.startsWith("Leyendo")||status.startsWith("Reading"))status=I18n.f("%s: completado","%s: completed",label);
            appendLog(I18n.f("%s: completado","%s: completed",label));saveDraft();
        }catch(Exception e){status=(e instanceof InterruptedIOException?I18n.t("Cancelado: ","Cancelled: "):"Error: ")+e.getMessage();appendLog(status+". "+I18n.t("Si se enviaron cambios, sincronice para consultar el estado real.","If changes were sent, sync to read the actual state."));
        }finally{busy.set(false);job="";notifyChanged();}});
    }
    public void cancel(){session.cancel();status=I18n.t("Cancelando la operación…","Cancelling operation…");notifyChanged();}
    public void publish(byte[] bytes,String name,String mime){output=bytes;outputName=name;outputMime=mime;status=I18n.t("Archivo preparado. Pulse Guardar archivo preparado para elegir dónde guardarlo.","File prepared. Tap Save prepared file to choose where to save it.");notifyChanged();}
    public void saveDraft(){try{String json;synchronized(engine){json=engine.state.json().toString(2);}android.util.AtomicFile file=new android.util.AtomicFile(new File(getFilesDir(),"draft.json"));FileOutputStream out=null;try{out=file.startWrite();out.write(json.getBytes(StandardCharsets.UTF_8));file.finishWrite(out);}catch(IOException e){file.failWrite(out);throw e;}}catch(Exception e){appendLog(I18n.f("No se pudo guardar el borrador local: %s","Could not save local draft: %s",e.getMessage()));}}
    public synchronized void appendLog(String line){log.append(Engine.utc()).append(' ').append(line).append('\n');if(log.length()>150000)log.delete(0,log.length()-120000);}
    public synchronized String logs(){return log.toString();}
    public synchronized void clearLog(){log.setLength(0);}
    public void notifyChanged(){main.post(()->{if(notifyQueued)return;notifyQueued=true;main.postDelayed(()->{notifyQueued=false;Runnable r=listener;if(r!=null)r.run();},180);});}
}
