package app.studio.privateworkbench;
import android.content.Context;import android.security.keystore.*;import java.security.*;import javax.crypto.*;import javax.crypto.spec.GCMParameterSpec;import java.io.*;
final class Vault{
 final Context ctx;final File file;static final String ALIAS="jason_studio_device_v1";Vault(Context c){ctx=c;file=new File(c.getNoBackupFilesDir(),"device.v1");}
 KeyStore ks()throws Exception{KeyStore k=KeyStore.getInstance("AndroidKeyStore");k.load(null);return k;}
 void save(Profile p)throws Exception{KeyStore k=ks();if(!k.containsAlias(ALIAS)){KeyGenerator g=KeyGenerator.getInstance("AES","AndroidKeyStore");g.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());g.generateKey();}
 Cipher c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.ENCRYPT_MODE,k.getKey(ALIAS,null));byte[] enc=c.doFinal((p.ip+"\n"+p.key).getBytes("UTF-8"));android.util.AtomicFile a=new android.util.AtomicFile(file);FileOutputStream f=a.startWrite();try{f.write(c.getIV());f.write(enc);a.finishWrite(f);}catch(Exception e){a.failWrite(f);throw e;}}
 Profile load()throws Exception{byte[] b=new android.util.AtomicFile(file).readFully();if(b.length<30||b.length>512)throw new IOException();Cipher c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.DECRYPT_MODE,ks().getKey(ALIAS,null),new GCMParameterSpec(128,b,0,12));String[] s=new String(c.doFinal(b,12,b.length-12),"UTF-8").split("\n");if(s.length!=2)throw new IOException();return Profile.fromParts(s[0],s[1]);}
 void clear(){new android.util.AtomicFile(file).delete();try{ks().deleteEntry(ALIAS);}catch(Exception ignored){}}
}