package app.studio.privateworkbench;

import java.util.*;
import java.io.*;
import java.nio.charset.StandardCharsets;

public final class Profile {
 public static final String HOST = "studio.example.invalid";
 public static final String ENTRY = "https://"+HOST+"/", DEVICE_PREFIX="192.0.2.", PIN="AgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgI=";
 private static final String TARGET="192.0.2.1", NAME="Jason-Studio-Private";
 public final String ip; final String key;
 Profile(String ip,String key){this.ip=ip;this.key=key;}
 public static String read(InputStream in) throws IOException {
  try(InputStream s=in;ByteArrayOutputStream b=new ByteArrayOutputStream()){byte[] a=new byte[4096];for(int n;(n=s.read(a))!=-1;){if(b.size()+n>1000000)throw bad();b.write(a,0,n);}return new String(b.toByteArray(),StandardCharsets.UTF_8);}
 }
 private static IOException bad(){return new IOException("不是这台 Studio 的手机或平板连接文件。");}
 private static String unquote(String s){s=s.trim(); if(s.length()>=2 && ((s.charAt(0)=='\'' && s.endsWith("'"))||(s.charAt(0)=='"' && s.endsWith("\""))))return s.substring(1,s.length()-1);return s;}
 static boolean validKey(String s){try{return s!=null && s.matches("[A-Za-z0-9+/]{43}=")&& java.util.Base64.getDecoder().decode(s).length==32 && !s.matches("A{43}=");}catch(Exception e){return false;}}
 static Profile fromParts(String ip,String key) throws IOException {if(!("192.0.2.2".equals(ip)||"192.0.2.4".equals(ip)) || !validKey(key))throw bad();return new Profile(ip,key);}
 public static Profile parse(String text) throws IOException{
  if(text.indexOf('\0')>=0 || text.length()>1000000) throw bad();
  String section=""; boolean in=false,allowList=false, pinnedHost=false;int base=-1,hit=0; Map<String,String> m=new HashMap<>();Set<String> allowed=new HashSet<>();
  for(String raw:text.replace("\uFEFF","").split("\\r?\\n")){
   String s=raw.trim();if(s.isEmpty()||s.startsWith("#"))continue;
   int indent=raw.indexOf(s); if(indent==0&&!s.startsWith("-")&&s.matches("[A-Za-z0-9_-]+:.*")){section=s.split(":",2)[0];in=false;allowList=false;continue;}
   if(section.equals("hosts") && s.equals(HOST+": "+TARGET))pinnedHost=true;
   if(!section.equals("proxies"))continue;
   if(s.startsWith("- name:")){in=NAME.equals(unquote(s.substring(7)));allowList=false;if(in){hit++;base=indent;}continue;}
   if(!in)continue;
   if(s.startsWith("- ")&&allowList && indent>=base+2) {allowed.add(unquote(s.substring(2)));continue;}
   if(indent<=base) {in=false;continue;}
   int colon=s.indexOf(':');if(colon<=0)throw bad();String k=s.substring(0,colon),v=unquote(s.substring(colon+1));
   if(m.put(k,v)!=null)throw bad(); allowList=k.equals("allowed-ips");
   if(allowList && !v.isEmpty()){if(!v.equals("[192.0.2.1/32]"))throw bad();allowed.add(TARGET+"/32");}
  }
  if(hit!=1 || !pinnedHost || !"wireguard".equals(m.get("type")) || !"198.51.100.7".equals(m.get("server")) || !"51820".equals(m.get("port")) || !PIN.equals(m.get("public-key")) || !allowed.equals(Collections.singleton(TARGET+"/32")))throw bad();
  // Only copy these two verified scalar fields. Never execute the imported document.
  return fromParts(m.get("ip"),m.get("private-key"));
 }
 public String render(int port){if(port<1024||port>65535)throw new IllegalArgumentException();
  return "port: "+port+"\nbind-address: 127.0.0.1\nallow-lan: false\nmode: rule\nlog-level: silent\nipv6: false\ngeo-auto-update: false\nprofile:\n  store-selected: false\nhosts:\n  "+HOST+": "+TARGET+"\ndns:\n  enable: false\n  use-hosts: true\nproxies:\n- name: studio\n  type: wireguard\n  server: 198.51.100.7\n  port: 51820\n  ip: "+ip+"\n  private-key: '"+key+"'\n  public-key: '"+PIN+"'\n  allowed-ips:\n  - "+TARGET+"/32\n  udp: false\n  mtu: 1280\n  persistent-keepalive: 25\n  remote-dns-resolve: false\nrules:\n- AND,((DOMAIN,"+HOST+"),(DST-PORT,443)),studio\n- MATCH,REJECT\n";
 }
}