package org.tonemutant.android;

import android.content.Context;
import android.media.midi.*;
import android.os.*;
import java.io.*;
import java.util.*;
import java.util.function.Consumer;

/** Android system MIDI transport; supports independent input and output port selection. */
public final class AndroidMidi implements MidiSession.Transport {
    public final MidiManager manager;
    public final Handler main=new Handler(Looper.getMainLooper());
    private MidiDevice receiveDevice,sendDevice;
    private MidiInputPort sendPort;
    private MidiOutputPort receivePort;
    private volatile int generation;
    public volatile Consumer<String> status=s->{};
    public volatile Runnable devicesChanged=()->{};
    public MidiSession session;
    private volatile boolean ready;
    public AndroidMidi(Context context) {
        manager=(MidiManager)context.getSystemService(Context.MIDI_SERVICE);
        if(manager!=null)manager.registerDeviceCallback(new MidiManager.DeviceCallback(){
            @Override public void onDeviceAdded(MidiDeviceInfo info){
                devicesChanged.run();
                if(!ready)status.accept(I18n.t("Nuevo dispositivo MIDI detectado. Seleccione los puertos y pulse Conectar.", "New MIDI device detected. Select ports and tap Connect."));
            }
            @Override public void onDeviceRemoved(MidiDeviceInfo info){
                if((receiveDevice!=null&&receiveDevice.getInfo().getId()==info.getId())||(sendDevice!=null&&sendDevice.getInfo().getId()==info.getId())) {
                    close();status.accept(I18n.t("Dispositivo MIDI desconectado. Vuelva a conectar los puertos.", "MIDI device disconnected. Reconnect the ports."));
                }
                devicesChanged.run();
            }
        },main);
    }
    public static final class Port {
        public final MidiDeviceInfo device; public final int number; public final String label;
        Port(MidiDeviceInfo device,MidiDeviceInfo.PortInfo port) {
            this.device=device;number=port.getPortNumber();Bundle b=device.getProperties();
            String portName=port.getName();
            label=b.getString(MidiDeviceInfo.PROPERTY_NAME,I18n.t("Dispositivo MIDI", "MIDI Device"))+" · "+(portName==null||portName.isEmpty()?I18n.t("puerto ", "port ")+(number+1):portName);
        }
        @Override public String toString(){return label;}
    }
    @SuppressWarnings("deprecation")
    private Collection<MidiDeviceInfo> midiDevices() {
        if (manager == null) return Collections.emptyList();
        if (Build.VERSION.SDK_INT >= 33) {
            return manager.getDevicesForTransport(MidiManager.TRANSPORT_MIDI_BYTE_STREAM);
        }
        MidiDeviceInfo[] arr = manager.getDevices();
        return arr == null ? Collections.emptyList() : Arrays.asList(arr);
    }
    public List<Port> ports(boolean receiving) {
        List<Port> result=new ArrayList<>();if(manager==null)return result;
        for(MidiDeviceInfo info:midiDevices())for(MidiDeviceInfo.PortInfo port:info.getPorts())
            if(port.getType()==(receiving?MidiDeviceInfo.PortInfo.TYPE_OUTPUT:MidiDeviceInfo.PortInfo.TYPE_INPUT))result.add(new Port(info,port));
        return result;
    }
    public static int preferredIndex(List<Port> ports, String savedLabel) {
        if (ports == null || ports.isEmpty()) return -1;
        return preferredLabelIndex(ports.stream().map(p -> p.label).collect(java.util.stream.Collectors.toList()), savedLabel);
    }
    public static int preferredLabelIndex(List<String> labels, String savedLabel) {
        if (labels == null || labels.isEmpty()) return -1;
        if (savedLabel != null && !savedLabel.isEmpty()) {
            for (int i = 0; i < labels.size(); i++) {
                if (savedLabel.equals(labels.get(i))) return i;
            }
        }
        for (int i = 0; i < labels.size(); i++) {
            if (labels.get(i).toUpperCase(Locale.ROOT).contains("CASIO")) return i;
        }
        return 0;
    }
    public void open(Port receiving,Port sending) {
        close();final int request=generation;
        if(manager==null){status.accept(I18n.t("Este dispositivo no ofrece el servicio MIDI de Android", "This device does not provide the Android MIDI service"));return;}
        if(receiving==null||sending==null){status.accept(I18n.t("Seleccione los puertos MIDI de entrada y salida", "Select the MIDI input and output ports"));return;}
        status.accept(I18n.t("Abriendo puertos MIDI…", "Opening MIDI ports…"));
        manager.openDevice(sending.device,device->{
            if(request!=generation){quiet(device);return;}
            if(device==null){status.accept(I18n.t("No se pudo abrir la salida MIDI", "Could not open MIDI output"));return;}
            sendDevice=device;try{sendPort=device.openInputPort(sending.number);}catch(RuntimeException e){close();status.accept(I18n.f("No se pudo abrir la salida MIDI: %s", "Could not open MIDI output: %s", e.getMessage()));return;}
            if(sendPort==null){close();status.accept(I18n.t("La salida MIDI está ocupada o no está disponible", "MIDI output is busy or unavailable"));return;}
            if(receiving.device.getId()==sending.device.getId()) {receiveDevice=device;finishReceive(receiving,request);} else {
                try{manager.openDevice(receiving.device,input->{
                    if(request!=generation){quiet(input);return;}
                    receiveDevice=input;finishReceive(receiving,request);
                },main);}catch(RuntimeException e){close();status.accept(I18n.f("No se pudo solicitar la entrada MIDI: %s", "Could not request MIDI input: %s", e.getMessage()));}
            }
        },main);
    }
    private void finishReceive(Port port,int request) {
        if(request!=generation)return;
        if(receiveDevice==null){close();status.accept(I18n.t("No se pudo abrir la entrada MIDI", "Could not open MIDI input"));return;}
        try{receivePort=receiveDevice.openOutputPort(port.number);}catch(RuntimeException e){close();status.accept(I18n.f("No se pudo abrir la entrada MIDI: %s", "Could not open MIDI input: %s", e.getMessage()));return;}
        if(receivePort==null){close();status.accept(I18n.t("La entrada MIDI no está disponible", "MIDI input is unavailable"));return;}
        session.stream.reset();receivePort.connect(new MidiReceiver(){
            @Override public void onSend(byte[] data,int offset,int count,long timestamp){if(request==generation)session.stream.accept(data,offset,count);}
        });
        ready=true;status.accept(I18n.t("MIDI conectado. Pulse Sincronizar para leer el teclado.", "MIDI connected. Tap Sync to read the keyboard."));
    }
    @Override public synchronized void send(byte[] packet)throws IOException {if(!ready||sendPort==null)throw new IOException(I18n.t("MIDI desconectado", "MIDI disconnected"));sendPort.send(packet,0,packet.length);}
    @Override public boolean connected(){return ready;}
    private static void quiet(Closeable c){if(c!=null)try{c.close();}catch(IOException ignored){}}
    public synchronized void close() {
        generation++;ready=false;if(session!=null)session.cancel();quiet(receivePort);quiet(sendPort);
        quiet(receiveDevice);if(sendDevice!=receiveDevice)quiet(sendDevice);
        receiveDevice=sendDevice=null;sendPort=null;receivePort=null;
    }
}
