package org.tonemutant.android;

import org.junit.*;
import static org.junit.Assert.*;
import org.json.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public class ProtocolTest {
    static String resource(String name)throws Exception {try(java.io.InputStream in=ProtocolTest.class.getClassLoader().getResourceAsStream(name)){if(in==null)throw new Exception("Missing "+name);return new String(in.readAllBytes(),StandardCharsets.UTF_8);}}
    static byte[] bytes(JSONArray a)throws Exception {byte[] b=new byte[a.length()];for(int i=0;i<b.length;i++)b[i]=(byte)a.getInt(i);return b;}
    static JSONObject oracle;static Catalog catalog;
    @BeforeClass public static void setup()throws Exception{oracle=new JSONObject(resource("oracle.json"));catalog=new Catalog(resource("catalog.json"));}
    @Test public void all14BitIntegers(){for(int n=0;n<16384;n++){assertEquals(n,Protocol.number(Protocol.pair(n),0));}for(int n:new int[]{-1,16384}){try{Protocol.pair(n);fail();}catch(IllegalArgumentException expected){}}}
    @Test public void pythonParameterEncodingAndDecoding()throws Exception {
        JSONArray groups=oracle.getJSONArray("parameters");int checked=0;
        for(int j=0;j<groups.length();j++){JSONObject o=groups.getJSONObject(j);String g=o.getString("group"),name=o.getString("name");List<Catalog.Param> list=g.equals("main")?catalog.main:g.equals("advanced")?catalog.advanced:catalog.effect(Integer.parseInt(g)).parameters;
            Catalog.Param p=list.stream().filter(x->x.name.equals(name)).findFirst().get();JSONArray encoded=o.getJSONArray("encoded"),decoded=o.getJSONArray("decoded");
            for(int i=0;i<encoded.length();i++){int v=o.getInt("min")+i,wire=encoded.getInt(i);assertEquals(name+" encode "+v,wire,p.encode(v,catalog));assertEquals(name+" decode "+wire,decoded.getInt(i),p.decode(wire,catalog));checked++;}}
        assertEquals(24276,checked);
    }
    @Test public void attackAllOffGridValuesMatchPython()throws Exception {JSONArray a=oracle.getJSONArray("attack_decode");for(int n=0;n<a.length();n++)assertEquals("raw "+n,a.getInt(n),catalog.main.get(0).decode(n,catalog));}
    @Test public void delayPreservesLeadingZeros()throws Exception {for(Catalog.Effect e:catalog.effects)for(Catalog.Param p:e.parameters)if(p.type.equals("SPECIAL_DELAY_KNOB")){ToneState.Dsp d=new ToneState.Dsp();d.select(e,"CT-X3000/5000");for(int v=1;v<=1099;v++){d.values.put(p.name,v);byte[] a=d.bytes(catalog,"CT-X3000/5000");assertEquals(v,100*Protocol.u(a[12])+Protocol.u(a[13]));}}}
    @Test public void packingMatchesPython()throws Exception{JSONArray a=oracle.getJSONArray("packing");for(int i=0;i<a.length();i++){JSONObject v=a.getJSONObject(i);byte[] raw=bytes(v.getJSONArray("raw")),packed=bytes(v.getJSONArray("packed"));assertArrayEquals(packed,Protocol.packed(raw));assertArrayEquals(raw,Protocol.unpacked(packed));}}
    @Test public void packetHeadersMatchPython()throws Exception{JSONArray a=oracle.getJSONArray("packets");for(int i=0;i<a.length();i++){JSONObject o=a.getJSONObject(i);assertArrayEquals(bytes(o.getJSONArray("packet")),Protocol.parameter(o.getBoolean("tx"),3,3,129,o.getInt("block"),o.getInt("parameter"),o.getInt("index"),o.getInt("length"),bytes(o.getJSONArray("data"))));}}
    @Test public void bulkCrcMatchesPythonAndRejectsDamage()throws Exception {byte[] raw=new byte[128];for(int i=0;i<128;i++)raw[i]=(byte)i;byte[] p=Protocol.bulk(3,1,99,raw);assertArrayEquals(bytes(oracle.getJSONArray("bulk_packet")),p);assertArrayEquals(raw,Protocol.bulkData(p));p[20]^=1;try{Protocol.bulkData(p);fail();}catch(IllegalArgumentException expected){}}
    @Test public void fullToneAssemblyMatchesPythonByteForByte()throws Exception {
        Map<String,byte[]> data=new HashMap<>();JSONArray a=oracle.getJSONArray("raw_parameters");for(int i=0;i<a.length();i++){JSONObject o=a.getJSONObject(i);data.put(o.getInt("parameter")+":"+o.getInt("block"),bytes(o.getJSONArray("data")));}
        byte[] raw=ToneAssembler.assemble((p,b)->{byte[] v=data.get(p+":"+b);if(v==null)throw new Exception("missing");return v;},"Android");
        assertArrayEquals(bytes(oracle.getJSONArray("assembled")),raw);assertArrayEquals(bytes(oracle.getJSONArray("wrapped")),Protocol.wrap(raw));assertArrayEquals(raw,Protocol.unwrap(Protocol.wrap(raw)));
        data.remove("200:0");try{ToneAssembler.assemble((p,b)->{byte[] v=data.get(p+":"+b);if(v==null)throw new Exception("missing");return v;},"Android");fail();}catch(Exception expected){assertEquals("missing",expected.getMessage());}
    }
    @Test public void tonRejectsMalformedFiles()throws Exception{byte[] raw=new byte[456];byte[] file=Protocol.wrap(raw);for(int position:new int[]{16,24,28,32,488}){byte[] corrupt=file.clone();corrupt[position]^=1;try{Protocol.unwrap(corrupt);fail("position "+position);}catch(IllegalArgumentException expected){}}for(int n:new int[]{0,1,35,491,493}){try{Protocol.unwrap(new byte[n]);fail();}catch(IllegalArgumentException expected){}}}
    @Test public void nameDoesNotExpandToneOrSplitUtf8(){byte[] raw=new byte[456];Protocol.rename(raw,"ABCDEFGH");assertEquals(0,raw[430]);for(String name:new String[]{"123456789","á","\n"})try{Protocol.rename(raw,name);fail();}catch(IllegalArgumentException expected){}}
    @Test public void fragmentedSysexAndRealtimeAndRunningStatus(){List<byte[]> result=new ArrayList<>();Protocol.Stream stream=new Protocol.Stream(result::add);byte[] data={(byte)240,68,25,(byte)248,1,127,10,(byte)247,(byte)176,0,4,0,5,(byte)192,6,7};for(byte b:data)stream.accept(new byte[]{b},0,1);assertEquals(6,result.size());assertEquals(248,Protocol.u(result.get(0)[0]));assertArrayEquals(new byte[]{(byte)240,68,25,1,127,10,(byte)247},result.get(1));assertArrayEquals(new byte[]{(byte)176,0,5},result.get(3));assertArrayEquals(new byte[]{(byte)192,7},result.get(5));}
    @Test public void streamBoundedAndRecovers(){List<byte[]> result=new ArrayList<>();Protocol.Stream stream=new Protocol.Stream(result::add);byte[] over=new byte[70000];over[0]=(byte)240;stream.accept(over,0,over.length);byte[] good=Protocol.start(true);stream.accept(good,0,good.length);assertArrayEquals(good,result.get(result.size()-1));}
    @Test public void parserNeverThrowsForRandomMidi(){Protocol.Stream stream=new Protocol.Stream(p->{});Random rng=new Random(42);for(int i=0;i<5000;i++){byte[] a=new byte[rng.nextInt(200)];rng.nextBytes(a);stream.accept(a,0,a.length);}}
    @Test public void hexValidation(){assertArrayEquals(new byte[]{(byte)240,68,(byte)247},Protocol.parseHex("F0 44\nF7"));for(String s:new String[]{"","F","ZZ","0xF0"})try{Protocol.parseHex(s);fail();}catch(IllegalArgumentException expected){}}
}
