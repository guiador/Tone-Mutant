package org.tonemutant.android;

import org.json.*;
import java.util.*;

/** Definitions generated directly from the desktop catalogs, never inferred from UI labels. */
public final class Catalog {
    public final JSONObject data;
    public final List<String> models = new ArrayList<>();
    public final List<Param> main = new ArrayList<>(), advanced = new ArrayList<>();
    public final List<Effect> effects = new ArrayList<>();
    public final int[] attack;
    public final Set<String> shortNames = new HashSet<>();
    public Catalog(String json) throws JSONException {
        data = new JSONObject(json); JSONArray a=data.getJSONArray("models");
        for(int i=0;i<a.length();i++) models.add(a.getString(i));
        loadParams(data.getJSONArray("main"),main); loadParams(data.getJSONArray("advanced"),advanced);
        a=data.getJSONArray("dsp"); for(int i=0;i<a.length();i++) effects.add(new Effect(a.getJSONObject(i)));
        a=data.getJSONArray("attack"); attack=new int[a.length()]; for(int i=0;i<a.length();i++) attack[i]=a.getInt(i);
        a=data.getJSONArray("short"); for(int i=0;i<a.length();i++) shortNames.add(a.getString(i));
    }
    private static void loadParams(JSONArray a,List<Param> out) throws JSONException { for(int i=0;i<a.length();i++) out.add(new Param(a.getJSONObject(i))); }
    public String tr(String s) {
        if (!I18n.isSpanish()) return s;
        JSONObject map = data.optJSONObject("translations");
        return map == null ? s : map.optString(s, s);
    }
    public List<Instrument> instruments(String model) throws JSONException {
        JSONArray a=data.getJSONObject("instruments").getJSONArray(model); List<Instrument> out=new ArrayList<>();
        for(int i=0;i<a.length();i++) out.add(new Instrument(a.getJSONObject(i))); return out;
    }
    public Effect effect(int id) { for(Effect e:effects) if(e.id==id) return e; return null; }
    public Effect effect(String name) { for(Effect e:effects) if(e.name.equals(name)) return e; return null; }
    public Param find(String name, boolean adv) { for(Param p:adv?advanced:main) if(p.name.equals(name)) return p; return null; }
    public boolean hasMemory(String model) { return !model.equals("CT-X700/800"); }
    public static final class Param {
        public final String name,label,labelEn,help,helpEn,type; public final int id,number,block; public final JSONArray choices;
        Param(JSONObject o) throws JSONException {
            name=o.getString("name"); label=o.getString("display_name_es"); labelEn=o.optString("display_name_en", name);
            help=o.getString("description_es"); helpEn=o.optString("description_en", help);
            type=o.getString("type");
            id=o.getInt("id"); number=o.optInt("parameter_number",-1); block=o.optInt("block",0); choices=o.getJSONArray("choices");
        }
        public String label() { return I18n.isSpanish() ? label : labelEn; }
        public String help() { return I18n.isSpanish() ? help : helpEn; }
        public boolean combo() { return type.equals("COMBO"); }
        public boolean experimental() { return number>=0 && !Arrays.asList(42,44,80).contains(number); }
        public int min(String model) { return combo()?0:name.equals("Octave Shift")&&model.equals("CT-X700/800")?-2:choices.optInt(0); }
        public int max(String model) {
            if(combo()) return number==42&&model.equals("CT-X700/800")?2:choices.length()-1;
            return name.equals("Octave Shift")&&model.equals("CT-X700/800")?2:choices.optInt(1);
        }
        public int clamp(int v,String model) { return Math.max(min(model),Math.min(max(model),v)); }
        public void validate(int v,String model) {
            if(v!=clamp(v,model)) throw new IllegalArgumentException(I18n.f("%s: valor fuera de rango (%d…%d)", "%s: value out of range (%d…%d)", label(), min(model), max(model)));
        }
        public String key() { return number+":"+block; }
        public int encode(int v, Catalog c) {
            if(type.equals("SPECIAL_ATK_REL_KNOB")) return c.attack[v];
            if(type.equals("KNOB_X2")) return v*2;
            if(type.equals("KNOB")&&choices.optInt(1)!=127) return v+(name.equals("Octave Shift")||choices.optInt(1)==3?4:64);
            return v;
        }
        public int decode(int raw,Catalog c) {
            if(type.equals("SPECIAL_ATK_REL_KNOB")) { for(int i=0;i<c.attack.length;i++) { if(raw==c.attack[i]) return i; if(raw>c.attack[i]) return Math.max(0,i-1); } return c.attack.length-1; }
            if(type.equals("KNOB_X2")) return (int)Math.rint(raw/2.0);
            if(type.equals("KNOB")&&choices.optInt(1)!=127) return raw-(name.equals("Octave Shift")||choices.optInt(1)==3?4:64);
            if(name.equals("Vibrato Type")&&raw==15) return 0;
            return raw;
        }
        public String display(int value,Catalog c,String model) {
            if (!combo()) return Integer.toString(value);
            if (number==42&&model.equals("CT-X700/800")&&value==2) return I18n.t("Ambas", "Both");
            return c.tr(choices.optString(value));
        }
    }
    public static final class Effect {
        public final int id; public final String name,label,labelEn,help,helpEn; public final List<Param> parameters=new ArrayList<>();
        Effect(JSONObject o) throws JSONException {
            id=o.getInt("id"); name=o.getString("name");
            label=o.getString("label"); labelEn=o.optString("label_en", name);
            help=o.getString("help"); helpEn=o.optString("help_en", help);
            loadParams(o.getJSONArray("parameters"),parameters);
        }
        public String label() { return I18n.isSpanish() ? label : labelEn; }
        public String help() { return I18n.isSpanish() ? help : helpEn; }
        public boolean experimental() { return name.contains("(hidden)"); }
        @Override public String toString(){return label();}
    }
    public static final class Instrument {
        public final int id,bank,program; public final String name;
        public Instrument(JSONObject o) throws JSONException { id=o.getInt("id"); bank=o.getInt("bank"); program=o.getInt("program"); name=o.getString("name"); }
        public JSONObject json() throws JSONException { return new JSONObject().put("id",id).put("name",name).put("bank",bank).put("program",program); }
        @Override public String toString(){return id+". "+name;}
    }
}
