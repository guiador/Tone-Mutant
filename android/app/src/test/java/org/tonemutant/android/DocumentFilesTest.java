package org.tonemutant.android;

import org.junit.*;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;
import org.robolectric.*;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowContentResolver;
import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import java.io.*;
import java.nio.file.Files;

@RunWith(RobolectricTestRunner.class)
@Config(sdk={24,25,35},application=android.app.Application.class)
public class DocumentFilesTest {
    public static class Provider extends ContentProvider {
        File file;String mode;boolean missing;
        public boolean onCreate(){return true;}
        public ParcelFileDescriptor openFile(Uri uri,String mode)throws FileNotFoundException{this.mode=mode;return missing?null:ParcelFileDescriptor.open(file,ParcelFileDescriptor.parseMode(mode));}
        public Cursor query(Uri u,String[] p,String s,String[] a,String o){return null;}
        public String getType(Uri u){return "application/octet-stream";}
        public Uri insert(Uri u,ContentValues v){return null;}
        public int delete(Uri u,String s,String[] a){return 0;}
        public int update(Uri u,ContentValues v,String s,String[] a){return 0;}
    }
    Provider provider;Uri uri=Uri.parse("content://tone.test/document");
    @Before public void setup()throws Exception{provider=new Provider();provider.file=File.createTempFile("tone-document", ".json",RuntimeEnvironment.getApplication().getCacheDir());android.content.pm.ProviderInfo info=new android.content.pm.ProviderInfo();info.authority="tone.test";provider.attachInfo(RuntimeEnvironment.getApplication(),info);ShadowContentResolver.registerProviderInternal("tone.test",provider);}
    @After public void cleanup(){if(provider.file!=null)provider.file.delete();}
    @Test public void savingShorterDocumentTruncatesOldContent()throws Exception{Files.write(provider.file.toPath(),new byte[4096]);byte[] expected="{}".getBytes(java.nio.charset.StandardCharsets.UTF_8);DocumentFiles.write(RuntimeEnvironment.getApplication().getContentResolver(),uri,expected);assertEquals("wt",provider.mode);assertArrayEquals(expected,Files.readAllBytes(provider.file.toPath()));}
    @Test public void failedProviderDoesNotReportSuccess()throws Exception{provider.missing=true;try{DocumentFiles.write(RuntimeEnvironment.getApplication().getContentResolver(),uri,new byte[0]);fail();}catch(IOException expected){}}
}
