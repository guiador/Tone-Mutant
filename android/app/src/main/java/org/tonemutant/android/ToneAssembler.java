package org.tonemutant.android;

import java.util.*;

/** Port of michgz/Tone Tyrant's current-tone HBR constructor, as adapted by Tone Mutant.
 * Every required address must have a real response; missing bytes are never fabricated. */
public final class ToneAssembler {
    public interface Source { byte[] get(int parameter,int block) throws Exception; }
    private final Source source;
    private ToneAssembler(Source source) {this.source=source;}
    private long v(int p,int block) throws Exception {return Protocol.integer(source.get(p,block));}
    private long v(int p) throws Exception{return v(p,0);}
    private int bounded(int p,int block,int limit) throws Exception {long v=v(p,block);Protocol.range(v,limit-1);return (int)v;}
    private void put(byte[] a,int offset,long v,int size) {Protocol.range(v,size==4?0xffffffffL:(1L<<(size*8))-1);for(int j=0;j<size;j++)a[offset+j]=(byte)(v>>(8*j));}
    private void field(byte[] a,int offset,int p,int block,int size) throws Exception {put(a,offset,v(p,block),size);}
    public static byte[] assemble(Source source,String name) throws Exception {return new ToneAssembler(source).build(name);}
    private byte[] build(String name) throws Exception {
        byte[] x=new byte[456]; Protocol.rename(x,name);
        for(int sound=0;sound<2;sound++) {
            int a=sound*20,b=sound*136;
            for(int j=0;j<3;j++){field(x,b+j*4,a+7,j,2);field(x,b+j*4+2,a+6,j,2);}
            int[] starts={0x0c,0x28,0x44,0x60},parameters={11,13,18,20};
            for(int k=0;k<4;k++) for(int j=0;j<7;j++){field(x,b+starts[k]+j*4,a+parameters[k],j,2);field(x,b+starts[k]+j*4+2,a+parameters[k]-1,j,2);}
            for(int j=0;j<2;j++)field(x,b+0x7c+j,a+8+j,0,1);
            for(int j=0;j<3;j++)field(x,b+0x7e+j,a+14+j,0,1);
            field(x,b+0x82,a+2,0,2);for(int j=0;j<3;j++)field(x,b+0x84+j,a+3+j,0,1);
            field(x,b+0x87,a+1,0,1);
        }
        int[] ps={56,57,58,60,61,62,63,64,65,67,68,69,70,71,72,73,74,75,76,77};
        for(int j=0;j<ps.length;j++)field(x,0x110+j,ps[j],0,1);
        field(x,0x180,93,0,1);field(x,0x181,97,0,1);field(x,0x182,98,0,1);
        field(x,0x184,100,0,4);field(x,0x188,101,0,4);
        for(int j=0;j<4;j++)field(x,0x18c+j,102+j,0,1);
        field(x,0x190,106,0,4);field(x,0x194,107,0,1);field(x,0x195,108,0,1);
        for(int j=0;j<10;j++)field(x,0x1b6+j,45+j,0,1);
        field(x,0x1c0,78,0,1);field(x,0x1c1,79,0,1);
        for(int j=0;j<3;j++)field(x,0x1c2+j,200+j,0,1);
        Arrays.fill(x,0x126,0x136,(byte)32);
        for(int j=0;j<4;j++) {
            long dsp=v(85,j); Protocol.range(dsp,16383); dsp+=bounded(86,j,2)*0x4000;
            put(x,0x136+j*18,dsp,2);byte[] data=source.get(87,j);
            if(data.length!=14&&data.length!=15)throw new IllegalArgumentException(I18n.f("DSP %d: datos incompletos", "DSP %d: incomplete data", j+1));
            System.arraycopy(data,0,x,0x138+j*18,data.length);
        }
        x[0x196]=(byte)bounded(109,0,2);for(int j=0;j<3;j++)field(x,0x197+j,110+j,0,1);
        x[0x19a]=(byte)(bounded(113,0,16)+16*bounded(114,0,2)+32*bounded(115,0,2)+64*bounded(116,0,4));
        x[0x17e]=(byte)(bounded(99,0,2)+2*bounded(96,0,2)+4*bounded(95,0,2)+8*bounded(94,0,4)+32*bounded(92,0,8));
        x[0x17f]=(byte)(2*bounded(91,0,2)+4*bounded(90,0,2)+8*bounded(89,0,4)+128*bounded(88,0,2));
        bounded(81,0,2); // Desktop compatibility: bit 2 is deliberately set for Data Manager.
        x[0x1a4]=(byte)(bounded(83,0,2)+2*bounded(82,0,2)+4+8*bounded(80,0,16)+128*bounded(55,0,2));
        x[0x1a5]=(byte)(bounded(44,0,2)+2*bounded(43,0,8)+32*bounded(42,0,4)+128*bounded(41,0,2));
        x[0x124]=(byte)(16*bounded(59,0,16)+bounded(66,0,16));
        for(int j=0;j<2;j++) {
            int b=0x19c+4*j, p117=bounded(117,j,16),p118=bounded(118,j,64),p119=bounded(119,j,64);
            x[b]=(byte)(p117+16*(p118%16));x[b+1]=(byte)(p118/16+4*p119);
            x[b+2]=(byte)(bounded(122,j,8)+8*bounded(121,j,2)+16*bounded(120,j,16));
        }
        return x;
    }
}
