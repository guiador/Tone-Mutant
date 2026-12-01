package org.tonemutant.android;

import org.junit.*;
import static org.junit.Assert.*;
import java.io.*;
import java.util.*;
import java.util.zip.*;

public class MemoryBackupTest {
    @Before public void setup(){I18n.setMode("es");}
    @After public void teardown(){I18n.setMode("auto");}
    byte[] zip(String[] names,byte[][] files)throws Exception{ByteArrayOutputStream out=new ByteArrayOutputStream();try(ZipOutputStream zip=new ZipOutputStream(out)){for(int i=0;i<names.length;i++){zip.putNextEntry(new ZipEntry(names[i]));zip.write(files[i]);zip.closeEntry();}}return out.toByteArray();}
    byte[] tone(){return Protocol.wrap(new byte[456]);}
    void rejected(byte[] bytes,String message)throws Exception{try{MemoryBackup.read(bytes);fail("Accepted invalid backup");}catch(IOException e){assertTrue(e.getMessage(),e.getMessage().contains(message));}}
    @Test public void acceptsFoldersAndMacMetadata()throws Exception{byte[] archive=zip(new String[]{"tonos/","tonos/tono-801.ton","__MACOSX/._tono-801.ton"},new byte[][]{new byte[0],tone(),new byte[]{1,2}});assertArrayEquals(new byte[456],MemoryBackup.read(archive).get(801));}
    @Test public void acceptsWindowsPathSeparatorsWithoutExtracting()throws Exception{Map<Integer,byte[]> parsed=MemoryBackup.read(zip(new String[]{"tonos\\tono-900.ton"},new byte[][]{tone()}));assertEquals(1,parsed.size());assertTrue(parsed.containsKey(900));}
    @Test public void rejectsDuplicateBasenames()throws Exception{rejected(zip(new String[]{"a/tono-801.ton","b/tono-801.ton"},new byte[][]{tone(),tone()}),"duplicada");}
    @Test public void rejectsInvalidPositionsAndUnexpectedFiles()throws Exception{for(String name:new String[]{"tono-800.ton","tono-901.ton","otro.txt"})rejected(zip(new String[]{name},new byte[][]{tone()}),name.equals("tono-800.ton")?"inválida":"inesperado");}
    @Test public void rejectsEmptyArchives()throws Exception{rejected(zip(new String[0],new byte[0][]),"no contiene");}
    @Test public void rejectsInvalidCrcAndOversizedTone()throws Exception{byte[] broken=tone();broken[50]^=1;rejected(zip(new String[]{"tono-801.ton"},new byte[][]{broken}),"inválido");rejected(zip(new String[]{"tono-801.ton"},new byte[][]{new byte[493]}),"demasiado grande");}
    @Test public void boundsIgnoredExpandedMetadata()throws Exception{rejected(zip(new String[]{"._metadata"},new byte[][]{new byte[1_000_001]}),"descomprimidos");}
    @Test public void boundsEntryCount()throws Exception{String[] names=new String[513];byte[][] files=new byte[513][];for(int i=0;i<513;i++){names[i]="dir"+i+"/";files[i]=new byte[0];}rejected(zip(names,files),"Demasiadas entradas");}
}
