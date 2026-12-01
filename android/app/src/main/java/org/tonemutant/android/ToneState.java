package org.tonemutant.android;

import org.json.*;
import java.util.*;

/** Desktop-compatible JSON: combo values are ONE-based on disk, zero-based internally. */
public final class ToneState {
    public final Catalog catalog;
    public String model="CT-X700/800", name="";
    public Catalog.Instrument parent;
    public final Map<String,Integer> values=new HashMap<>();
    public final Dsp[] dsp={new Dsp(),new Dsp(),new Dsp(),new Dsp()};
    public final int[] volumes=new int[4], pans=new int[4], tones=new int[4];
    public final boolean[] volumeKnown=new boolean[4], panKnown=new boolean[4], toneKnown=new boolean[4];
    public final Set<String> known=new HashSet<>();
    public boolean imported=false,nameProvided=false;
    public final Set<String> provided=new HashSet<>();
    public final boolean[] providedDsp=new boolean[4];
    public final Map<String,JSONObject> observations=new LinkedHashMap<>();
    public ToneState(Catalog c) { catalog=c; for(Catalog.Param p:c.main) values.put(p.key(),p.clamp(0,model)); for(Catalog.Param p:c.advanced) values.put(p.key(),p.clamp(0,model)); }
    public ToneState copy() {
        ToneState c = new ToneState(catalog);
        c.model = model;
        c.name = name;
        c.parent = parent;
        c.values.clear();
        c.values.putAll(values);
        for (int i = 0; i < 4; i++) {
            c.dsp[i] = dsp[i].copy();
            c.volumes[i] = volumes[i];
            c.pans[i] = pans[i];
            c.tones[i] = tones[i];
            c.volumeKnown[i] = volumeKnown[i];
            c.panKnown[i] = panKnown[i];
            c.toneKnown[i] = toneKnown[i];
            c.providedDsp[i] = providedDsp[i];
        }
        c.known.addAll(known);
        c.imported = imported;
        c.nameProvided = nameProvided;
        c.provided.addAll(provided);
        for (Map.Entry<String, JSONObject> entry : observations.entrySet()) {
            try {
                c.observations.put(entry.getKey(), new JSONObject(entry.getValue().toString()));
            } catch (JSONException ignored) {
                c.observations.put(entry.getKey(), entry.getValue());
            }
        }
        return c;
    }
    public int value(Catalog.Param p) { return values.getOrDefault(p.key(),p.min(model)); }
    public void setModel(String m) { if(!catalog.models.contains(m)) throw new IllegalArgumentException(I18n.t("Modelo desconocido", "Unknown model")); model=m; parent=null; for(Catalog.Param p:all()) values.put(p.key(),p.clamp(value(p),model)); invalidate(); }
    public void invalidate(){known.clear();Arrays.fill(volumeKnown,false);Arrays.fill(panKnown,false);Arrays.fill(toneKnown,false);for(Dsp d:dsp){d.known=false;d.parametersKnown=false;d.raw=null;}}
    public List<Catalog.Param> all() { List<Catalog.Param> a=new ArrayList<>(catalog.main); a.addAll(catalog.advanced); return a; }
    private JSONArray params(List<Catalog.Param> list,Map<String,Integer> data,boolean dsp) throws JSONException {
        JSONArray a=new JSONArray(); for(Catalog.Param p:list) { int v=dsp?data.getOrDefault(p.name,p.type.equals("SPECIAL_DELAY_KNOB")?1:p.clamp(0,model)):value(p);
            JSONObject o=new JSONObject().put("name",p.name).put("value",p.combo()?v+1:v);
            if(p.combo()) o.put("text",p.choices.getString(v).replace('\t',' ')); a.put(o); } return a;
    }
    public JSONObject json() throws JSONException {
        JSONObject modules=new JSONObject();
        for(int i=0;i<4;i++) { Dsp d=dsp[i]; Catalog.Effect e=catalog.effect(d.id); modules.put("dsp_"+(i+1),e==null?JSONObject.NULL:new JSONObject().put("name",e.name).put("parameters",params(e.parameters,d.values,true)).put("bypass",d.bypass)); }
        return new JSONObject().put("name",name).put("synthesizer_model",model).put("parent_tone",parent==null?JSONObject.NULL:parent.json())
            .put("parameters",params(catalog.main,values,false)).put("advanced_parameters",params(catalog.advanced,values,false)).put("dsp_modules",modules);
    }
    public static ToneState fromJson(Catalog c,JSONObject o,String fallbackModel) throws JSONException {
        if(!o.has("parameters")&&!o.has("advanced_parameters")&&!o.has("dsp_modules"))throw new IllegalArgumentException(I18n.t("El archivo no contiene un tono JSON de Tone Mutant", "The file does not contain a Tone Mutant JSON tone"));
        for(String key:new String[]{"parameters","advanced_parameters"})if(o.has(key)&&!(o.get(key) instanceof JSONArray))throw new IllegalArgumentException(I18n.f("Se esperaba una lista en %s", "Expected a list in %s", key));
        if(o.has("dsp_modules")&&!(o.get("dsp_modules") instanceof JSONObject))throw new IllegalArgumentException(I18n.t("Se esperaba un objeto dsp_modules", "Expected a dsp_modules object"));
        ToneState s=new ToneState(c); s.imported=true;s.nameProvided=o.has("name");s.setModel(o.optString("synthesizer_model",fallbackModel)); s.name=o.optString("name","");
        if(s.name.length()>256) throw new IllegalArgumentException(I18n.t("Nombre de tono demasiado largo", "Tone name is too long"));
        JSONObject parent=o.optJSONObject("parent_tone");
        if(parent!=null) { for(Catalog.Instrument i:c.instruments(s.model)) if(i.bank==parent.optInt("bank",-1)&&i.program==parent.optInt("program",-1)) {s.parent=i;break;} }
        s.loadParams(o.optJSONArray("parameters"),c.main,s.values,false);
        s.loadParams(o.optJSONArray("advanced_parameters"),c.advanced,s.values,false);
        JSONObject modules=o.optJSONObject("dsp_modules"); if(modules!=null) for(int i=0;i<4;i++) {
            String key="dsp_"+(i+1);s.providedDsp[i]=modules.has(key); if(!modules.has(key)||modules.isNull(key)) continue;
            JSONObject d=modules.getJSONObject(key); Catalog.Effect e=c.effect(d.getString("name"));
            if(e==null) throw new IllegalArgumentException(I18n.f("Efecto desconocido: %s", "Unknown effect: %s", d.optString("name")));
            s.dsp[i].select(e,s.model); s.dsp[i].bypass=d.optBoolean("bypass",false);
            s.loadParams(d.optJSONArray("parameters"),e.parameters,s.dsp[i].values,true);
        } return s;
    }
    private void loadParams(JSONArray a,List<Catalog.Param> definitions,Map<String,Integer> output,boolean dsp) throws JSONException {
        if(a==null) return; Set<String> seen=new HashSet<>();
        for(int i=0;i<a.length();i++) { JSONObject entry=a.getJSONObject(i); String name=entry.getString("name");
            if(!seen.add(name)) throw new IllegalArgumentException(I18n.f("Parámetro duplicado: %s", "Duplicate parameter: %s", name));
            Catalog.Param p=null; for(Catalog.Param def:definitions) if(def.name.equals(name)) {p=def;break;}
            if(p==null) throw new IllegalArgumentException(I18n.f("Parámetro desconocido: %s", "Unknown parameter: %s", name));
            Object raw=entry.get("value"); if(!(raw instanceof Number)||((Number)raw).doubleValue()!=((Number)raw).intValue()) throw new IllegalArgumentException(I18n.f("Valor no entero: %s", "Non-integer value: %s", name));
            int v=((Number)raw).intValue()-(p.combo()?1:0); p.validate(v,model); output.put(dsp?p.name:p.key(),v);if(!dsp)provided.add(p.key());
        }
    }
    public boolean containsExperimental() { for(Dsp d:dsp) {Catalog.Effect e=catalog.effect(d.id); if(e!=null&&e.experimental()) return true;} return false; }
    public static final class Dsp {
        public int id=0; public boolean bypass=true,known=false,parametersKnown=false; public byte[] raw;
        public final Map<String,Integer> values=new HashMap<>();
        public Dsp copy() {
            Dsp d = new Dsp();
            d.id = id;
            d.bypass = bypass;
            d.known = known;
            d.parametersKnown = parametersKnown;
            d.raw = raw == null ? null : raw.clone();
            d.values.putAll(values);
            return d;
        }
        public void select(Catalog.Effect e,String model) { id=e==null?0:e.id; values.clear(); raw=null; known=false;parametersKnown=false; bypass=e==null;
            if(e!=null) for(Catalog.Param p:e.parameters) values.put(p.name,p.type.equals("SPECIAL_DELAY_KNOB")?1:p.clamp(0,model)); }
        public byte[] bytes(Catalog c,String model) {
            if(raw!=null&&raw.length!=14)throw new IllegalArgumentException(I18n.t("El bloque DSP debe contener 14 bytes", "DSP block must contain 14 bytes"));
            byte[] out=raw==null?new byte[14]:raw.clone();for(byte b:out)Protocol.range(Protocol.u(b),127);Catalog.Effect e=c.effect(id);
            if(e!=null) for(int i=0;i<e.parameters.size();i++) {Catalog.Param p=e.parameters.get(i); Integer boxed=values.get(p.name);
                if(boxed==null&&raw!=null)continue; // Preserve the original device bytes for missing definitions.
                int v=boxed!=null?boxed:(p.type.equals("SPECIAL_DELAY_KNOB")?1:p.clamp(0,model));p.validate(v,model);
                if(p.type.equals("SPECIAL_DELAY_KNOB")) {out[12]=(byte)(v/100);out[13]=(byte)(v%100);} else {int encoded=p.encode(v,c);Protocol.range(encoded,127);out[i]=(byte)encoded;} }
            return out;
        }
    }
}
