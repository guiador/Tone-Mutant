package org.tonemutant.android;

import org.junit.*;
import static org.junit.Assert.*;
import org.json.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;

public class EngineTest {
    Catalog c;Engine engine;MidiSession session;Fake transport;
    static class Fake implements MidiSession.Transport {
        List<byte[]> sent=new ArrayList<>();java.util.function.Consumer<byte[]> onSend=p->{};boolean connected=true;
        public void send(byte[] p){sent.add(p);onSend.accept(p);}public boolean connected(){return connected;}
    }
    @Before public void setup()throws Exception{I18n.setMode("es");c=new Catalog(ProtocolTest.resource("catalog.json"));transport=new Fake();session=new MidiSession(transport);engine=new Engine(c,session);session.begin();}
    @After public void teardown(){I18n.setMode("auto");}
    @Test public void allCatalogsAndEffectsPresent()throws Exception{assertEquals(600,c.instruments("CT-X700/800").size());assertEquals(900,c.instruments("CT-X3000/5000").size());assertEquals(900,c.instruments("CT-X8000IN/9000IN").size());assertEquals(31,c.effects.size());assertEquals(14,c.main.size());assertEquals(13,c.advanced.size());assertEquals(3,c.effects.stream().filter(Catalog.Effect::experimental).count());}
    @Test public void modelSpecificLimits(){Catalog.Param octave=c.main.stream().filter(p->p.name.equals("Octave Shift")).findFirst().get(),note=c.advanced.stream().filter(p->p.number==42).findFirst().get();assertEquals(-2,octave.min("CT-X700/800"));assertEquals(2,octave.max("CT-X700/800"));assertEquals(4,octave.encode(0,c));assertEquals(2,note.max("CT-X700/800"));assertEquals(3,note.max("CT-X3000/5000"));}
    @Test public void jsonRoundtripAcrossAllEffectsAndModels()throws Exception{for(String model:c.models)for(Catalog.Effect e:c.effects){ToneState s=new ToneState(c);s.setModel(model);s.parent=c.instruments(model).get(0);s.name="Roundtrip";s.dsp[0].select(e,model);for(Catalog.Param p:e.parameters)s.dsp[0].values.put(p.name,p.max(model));JSONObject original=s.json();ToneState loaded=ToneState.fromJson(c,original,model);assertEquals(original.toString(),loaded.json().toString());}}
    @Test public void jsonCombosUseOneBasedValues()throws Exception{ToneState s=new ToneState(c);JSONObject json=s.json();JSONArray a=json.getJSONArray("parameters");for(int i=0;i<a.length();i++)if(a.getJSONObject(i).getString("name").equals("Vibrato Type"))assertEquals(1,a.getJSONObject(i).getInt("value"));}
    @Test public void invalidJsonRejectedWithoutMidiWrites()throws Exception{JSONObject json=engine.state.json();json.getJSONArray("parameters").getJSONObject(0).put("value",128);try{ToneState.fromJson(c,json,engine.state.model);fail();}catch(IllegalArgumentException expected){}assertTrue(transport.sent.isEmpty());assertEquals(0,engine.state.value(c.main.get(0)));}
    @Test public void duplicateAndFractionalJsonRejected()throws Exception{for(boolean duplicate:new boolean[]{true,false}){JSONObject json=engine.state.json();JSONArray a=json.getJSONArray("parameters");if(duplicate)a.put(a.getJSONObject(0));else a.getJSONObject(0).put("value",1.5);try{ToneState.fromJson(c,json,engine.state.model);fail();}catch(IllegalArgumentException expected){}}}
    @Test public void experimentalWriteBlockedAtEngine()throws Exception{Catalog.Param p=c.advanced.get(0);try{engine.parameter(p,0,true);fail();}catch(IllegalStateException expected){}assertTrue(transport.sent.isEmpty());Catalog.Effect e=c.effects.stream().filter(Catalog.Effect::experimental).findFirst().get();try{engine.effect(0,e.id);fail();}catch(IllegalStateException expected){}assertTrue(transport.sent.isEmpty());}
    @Test public void ctx800MemoryOperationsBlocked()throws Exception{try{engine.download(801);fail();}catch(IllegalStateException expected){}try{engine.upload(801,new byte[456]);fail();}catch(IllegalStateException expected){}assertTrue(transport.sent.isEmpty());}
    @Test public void currentReadsDoNotWrite()throws Exception{transport.onSend=p->{if(p.length>24&&p[5]==0)session.receive(Protocol.write(3,3,0,Protocol.number(p,16),Protocol.number(p,18),1,new byte[]{7}));};assertArrayEquals(new byte[]{7},session.query(3,3,0,0,44,1));assertEquals(1,transport.sent.size());assertEquals(0,transport.sent.get(0)[5]);}
    @Test public void queryCorrelatesEntireAddress()throws Exception{transport.onSend=p->{session.receive(Protocol.write(2,3,0,0,44,1,new byte[]{11}));session.receive(Protocol.write(3,1,0,0,44,1,new byte[]{12}));session.receive(Protocol.write(3,3,1,0,44,1,new byte[]{13}));session.receive(Protocol.write(3,3,0,1,44,1,new byte[]{14}));session.receive(Protocol.write(3,3,0,0,44,1,new byte[]{15}));};assertArrayEquals(new byte[]{15},session.query(3,3,0,0,44,1));}
    @Test public void cancellationInterruptsPendingQuery()throws Exception{ExecutorService executor=Executors.newSingleThreadExecutor();try{Future<?> result=executor.submit(()->{try{session.query(3,3,0,0,44,1);fail();}catch(InterruptedIOException expected){}catch(Exception e){throw new RuntimeException(e);}});Thread.sleep(60);session.cancel();result.get(1,TimeUnit.SECONDS);}finally{executor.shutdownNow();}}
    @Test public void disconnectedTransportCannotSend()throws Exception{transport.connected=false;try{session.send(Protocol.start(true));fail();}catch(IOException expected){}assertTrue(transport.sent.isEmpty());}
    @Test public void uploadsUseAcknowledged128ByteBlocks()throws Exception{engine.model("CT-X3000/5000");transport.onSend=p->{if(p[5]==8||p[5]==5)session.receive(Protocol.command(10,3,1,0));};engine.upload(801,new byte[456]);assertEquals(7,transport.sent.size());assertArrayEquals(Protocol.start(true),transport.sent.get(0));int size=0;for(byte[] p:transport.sent)if(p[5]==5){byte[] raw=Protocol.bulkData(p);assertTrue(raw.length<=128);size+=raw.length;}assertEquals(456,size);assertEquals(13,transport.sent.get(5)[5]);assertEquals(14,transport.sent.get(6)[5]);}
    @Test public void downloadChecksCrcAndLength()throws Exception{engine.model("CT-X3000/5000");final int[] count={0};transport.onSend=p->{if(p[5]==8)session.receive(Protocol.command(10,3,1,0));if(p[5]==4||p[5]==10){int n=count[0]++;if(n<4)session.receive(Protocol.bulk(3,1,0,new byte[n==3?72:128]));else session.receive(Protocol.command(13,3,1,0));}};assertEquals(456,engine.download(801).length);}
    @Test public void malformedForeignAndEchoDoNotChangeState()throws Exception{String before=engine.state.json().toString();Random r=new Random(7);for(int i=0;i<2000;i++){byte[] p=new byte[r.nextInt(100)];r.nextBytes(p);engine.receive(p);}byte[] echo=Protocol.read(3,3,0,0,44,1);engine.receive(echo);byte[] other=Protocol.write(3,3,0,0,44,1,new byte[]{1});other[2]=26;engine.receive(other);assertEquals(before,engine.state.json().toString());}
    @Test public void capturedSurveyReplaysWithoutWriting()throws Exception{JSONObject capture=new JSONObject(ProtocolTest.resource("ctx800-survey.json"));JSONArray a=capture.getJSONArray("requests");int count=0;for(int i=0;i<a.length();i++){JSONObject entry=a.getJSONObject(i),reply=entry.optJSONObject("reply");if(reply==null)continue;byte[] data=ProtocolTest.bytes(reply.getJSONArray("data"));session.receive(Protocol.write(reply.getInt("category"),reply.getInt("memory"),reply.getInt("parameter_set"),reply.getInt("block"),reply.getInt("parameter"),reply.getInt("length_field")+1,data));count++;}assertEquals(123,count);assertTrue(transport.sent.isEmpty());for(Catalog.Param p:engine.state.all())p.validate(engine.state.value(p),engine.state.model);}
    @Test public void snapshotsCompatibleAndOriginsExplicit()throws Exception{engine.loadCapture(ProtocolTest.resource("ctx800-survey.json"));JSONObject snapshot=engine.snapshot();assertEquals("ToneMutant experimental v1",snapshot.getString("format"));assertEquals(126,snapshot.getJSONArray("values").length());assertTrue(snapshot.getJSONArray("values").getJSONObject(0).getString("origin").contains("histórica"));assertEquals("No hay diferencias con la instantánea.",engine.compare(snapshot));engine.receive(Protocol.write(3,3,0,0,44,1,new byte[]{0}));assertTrue(engine.compare(snapshot).contains("44:0"));}
    @Test public void partialJsonSendsOnlyProvidedParameters()throws Exception{JSONObject partial=new JSONObject().put("parameters",new JSONArray().put(new JSONObject().put("name","Volume").put("value",55)));ToneState imported=ToneState.fromJson(c,partial,engine.state.model);engine.state.name="KeepName";engine.state.values.put(c.main.get(0).key(),35);engine.applyJson(imported,true);assertEquals(1,transport.sent.size());assertEquals(45,Protocol.number(transport.sent.get(0),18));assertEquals(55,Protocol.u(transport.sent.get(0)[24]));assertEquals(35,engine.state.value(c.main.get(0)));assertEquals("KeepName",engine.state.name);}
    @Test public void snapshotsAndWrongJsonTypesCannotBecomeTones()throws Exception{for(JSONObject o:new JSONObject[]{new JSONObject(),new JSONObject().put("parameters","bad"),new JSONObject().put("dsp_modules",new JSONArray())})try{ToneState.fromJson(c,o,engine.state.model);fail();}catch(IllegalArgumentException expected){}}
    @Test public void modelChangeInvalidatesLiveDspAndMixerData(){engine.state.dsp[0].raw=new byte[14];engine.state.dsp[0].parametersKnown=true;engine.state.volumeKnown[0]=true;engine.model("CT-X3000/5000");assertNull(engine.state.dsp[0].raw);assertFalse(engine.state.dsp[0].parametersKnown);assertFalse(engine.state.volumeKnown[0]);}
    @Test public void syncReadsAllControlsWithoutWriting()throws Exception{transport.onSend=p->{if(p[5]!=0)return;int parameter=Protocol.number(p,18),block=Protocol.number(p,16),category=Protocol.u(p[6]);byte[] data;
        if(parameter==0)data=new byte[16];else if(parameter==87)data=new byte[14];else if(parameter==85)data=new byte[]{127,127};else if(parameter==228)data=new byte[]{0,0};else{Catalog.Param found=null;for(Catalog.Param def:engine.state.all())if(def.number==parameter&&def.block==block)found=def;int size=found==null||c.shortNames.contains(found.name)?1:2;data=new byte[size];if(parameter==43)data[0]=4;}
        session.receive(Protocol.write(category,3,0,block,parameter,Protocol.number(p,22)+1,data));};engine.sync();assertEquals(27,engine.state.known.size());for(int i=0;i<4;i++){assertTrue(engine.state.volumeKnown[i]);assertTrue(engine.state.panKnown[i]);assertTrue(engine.state.toneKnown[i]);assertTrue(engine.state.dsp[i].parametersKnown);}assertTrue(transport.sent.stream().allMatch(p->p[5]==0));}
    @Test public void userMemoryNamesReadAll100Slots()throws Exception{engine.model("CT-X3000/5000");transport.onSend=p->{if(p[5]==0)session.receive(Protocol.write(3,1,Protocol.number(p,8),0,0,13,new byte[13]));};engine.names();assertEquals(100,engine.userNames.size());assertEquals(100,transport.sent.size());assertTrue(transport.sent.stream().allMatch(p->p[5]==0));}
    @Test public void uploadAcknowledgmentsAreMatchedToDestination()throws Exception{engine.model("CT-X3000/5000");transport.onSend=p->{if(p[5]==8)session.receive(Protocol.command(10,30,1,0));if(p[5]==5){session.receive(Protocol.command(10,3,1,0));session.receive(Protocol.command(10,3,1,99));}};engine.upload(900,new byte[456]);for(byte[] p:transport.sent)if(p[5]==5)assertEquals(99,Protocol.number(p,8));}
    @Test public void badBulkCrcFailsAndTerminatesSession()throws Exception{engine.model("CT-X3000/5000");transport.onSend=p->{if(p[5]==8)session.receive(Protocol.command(10,3,1,0));if(p[5]==4){byte[] corrupt=Protocol.bulk(3,1,0,new byte[128]);corrupt[12]^=1;session.receive(corrupt);}};try{engine.download(801);fail();}catch(IllegalArgumentException expected){assertTrue(expected.getMessage().contains("CRC"));}assertEquals(14,transport.sent.get(transport.sent.size()-1)[5]);}
    @Test public void invalidMemoryDestinationNeverSends()throws Exception{engine.model("CT-X3000/5000");for(int n:new int[]{0,800,901})try{engine.upload(n,new byte[456]);fail();}catch(IllegalArgumentException expected){}assertTrue(transport.sent.isEmpty());}
    @Test public void instrumentSelectionWritesParameter228()throws Exception{
        transport.onSend=p->{if(p[5]!=0)return;int parameter=Protocol.number(p,18),block=Protocol.number(p,16),category=Protocol.u(p[6]);byte[] data;
            if(parameter==0)data=new byte[16];else if(parameter==87)data=new byte[14];else if(parameter==85)data=new byte[]{127,127};else if(parameter==228)data=new byte[]{0,0};else{Catalog.Param found=null;for(Catalog.Param def:engine.state.all())if(def.number==parameter&&def.block==block)found=def;int size=found==null||c.shortNames.contains(found.name)?1:2;data=new byte[size];if(parameter==43)data[0]=4;}
            session.receive(Protocol.write(category,3,0,block,parameter,Protocol.number(p,22)+1,data));};
        engine.select(0,10,false);
        byte[] write=transport.sent.get(0);
        assertEquals(1,write[5]);
        assertEquals(2,Protocol.u(write[6]));
        assertEquals(228,Protocol.number(write,18));
        assertEquals(9,Protocol.number(write,24));
    }
    @Test public void dspBytesSafeWhenValuesIncomplete(){
        ToneState.Dsp d=new ToneState.Dsp();
        d.id=1;
        byte[] b=d.bytes(c,"CT-X3000/5000");
        assertNotNull(b);
        assertEquals(14,b.length);
    }
    @Test public void missingDspParametersPreserveDeviceBytes(){for(Catalog.Effect effect:c.effects){ToneState.Dsp dsp=new ToneState.Dsp();dsp.id=effect.id;dsp.raw=new byte[14];Arrays.fill(dsp.raw,(byte)37);assertArrayEquals(effect.name,dsp.raw,dsp.bytes(c,"CT-X3000/5000"));}}
    @Test public void missingDspWithoutDeviceUsesSelectedEffectDefaults(){for(Catalog.Effect effect:c.effects){ToneState.Dsp incomplete=new ToneState.Dsp();incomplete.id=effect.id;ToneState.Dsp selected=new ToneState.Dsp();selected.select(effect,"CT-X3000/5000");assertArrayEquals(effect.name,selected.bytes(c,"CT-X3000/5000"),incomplete.bytes(c,"CT-X3000/5000"));}}
    @Test public void jsonParentChangeUsesExactSevenBitToneAddress()throws Exception{ToneState imported=ToneState.fromJson(c,new JSONObject().put("parent_tone",c.instruments(engine.state.model).get(9).json()).put("parameters",new JSONArray()),engine.state.model);engine.applyJson(imported,false);assertEquals(1,transport.sent.size());byte[] packet=transport.sent.get(0);assertEquals(100,Protocol.u(packet[18]));assertEquals(1,Protocol.u(packet[19]));assertEquals(9,Protocol.number(packet,24));}
    @Test public void applyJsonSetsRawBytesSoDspCanBeEditedImmediately()throws Exception{
        Catalog.Effect effect=c.effects.stream().filter(e->!e.experimental()&&!e.parameters.isEmpty()).findFirst().get();
        ToneState template=new ToneState(c);template.dsp[0].select(effect,template.model);
        ToneState imported=ToneState.fromJson(c,template.json(),engine.state.model);
        assertNull(imported.dsp[0].raw);
        engine.applyJson(imported,true);
        assertNotNull(engine.state.dsp[0].raw);
        Catalog.Param firstParam=effect.parameters.get(0);
        int nextVal=firstParam.min(engine.state.model);
        engine.dspParameter(0,firstParam,nextVal);
        engine.randomDsp(0);
        assertTrue(transport.sent.size()>=5);
    }
    @Test public void programChangeIgnoresNonPerformanceChannelsAndSuppressesDoubleSync()throws Exception{
        int[] autoCount={0};
        engine.autoSync=()->autoCount[0]++;
        engine.receive(new byte[]{(byte)0xC9,5});
        assertEquals(0,autoCount[0]);
        engine.receive(new byte[]{(byte)0xC0,5});
        assertEquals(1,autoCount[0]);
        transport.onSend=p->{if(p[5]!=0)return;int parameter=Protocol.number(p,18),block=Protocol.number(p,16),category=Protocol.u(p[6]);byte[] data;
            if(parameter==0)data=new byte[16];else if(parameter==87)data=new byte[14];else if(parameter==85)data=new byte[]{127,127};else if(parameter==228)data=new byte[]{0,0};else{Catalog.Param found=null;for(Catalog.Param def:engine.state.all())if(def.number==parameter&&def.block==block)found=def;int size=found==null||c.shortNames.contains(found.name)?1:2;data=new byte[size];if(parameter==43)data[0]=4;}
            session.receive(Protocol.write(category,3,0,block,parameter,Protocol.number(p,22)+1,data));};
        engine.select(0,10,false);
        engine.receive(new byte[]{(byte)0xC0,9});
        assertEquals(1,autoCount[0]);
    }
    @Test public void undoSwapsToneStateBeforeRandomAndApplyJson()throws Exception{
        Catalog.Param attack=c.main.get(0);
        engine.parameter(attack,17,false);
        assertFalse(engine.canUndo());
        engine.randomMain();
        assertTrue(engine.canUndo());
        int randomized=engine.state.value(attack);
        engine.undo();
        assertEquals(17,engine.state.value(attack));
        assertTrue(engine.canUndo());
        engine.undo();
        assertEquals(randomized,engine.state.value(attack));
    }
    @Test public void i18nSwitchesCatalogAndEngineMessagesToEnglish()throws Exception{
        I18n.setMode("en");
        assertEquals("Attack Time",c.main.get(0).label());
        assertEquals("Mono 1-Band EQ",c.effects.get(0).label());
        engine.loadCapture(ProtocolTest.resource("ctx800-survey.json"));
        assertEquals("No differences from the snapshot.",engine.compare(engine.snapshot()));
        I18n.setMode("es");
        assertEquals("Tiempo de ataque",c.main.get(0).label());
    }
}
