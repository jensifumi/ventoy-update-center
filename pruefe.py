import json,re,urllib.request
from concurrent.futures import ThreadPoolExecutor
from ventoy_update_center import sources as S
from kandidaten import C
def reach(u):
    q=urllib.request.Request(u,headers={"User-Agent":S.UA,"Range":"bytes=0-65535"})
    try:
        with urllib.request.urlopen(q,timeout=40) as r:
            d=r.read(65536); cr=r.headers.get("Content-Range","").split("/")[-1]
            return f"{r.status} {r.headers.get('Content-Type')} {round(int(cr)/1e9,1) if cr.isdigit() else '?'}GB html={d[:15].lower().startswith(b'<!doc')} {r.geturl()[:60]}"
    except Exception as e: return "TOT "+str(e)
def one(a):
    pid,name,folder,checks=a; out=[]
    for n,c in enumerate(checks):
        p={"id":pid,"name":name,"filename_regex":c.get("file_regex",r"^Fedora-KDE-.*?(?P<v>[0-9]+-[0-9.]+)\.x86_64\.iso$"),"check":c}
        r=S.check_project(p)
        if r["status"]=="ok":
            return f"OK   {pid} [{n}] {r['version']} | {r['target_name']} | sha={'ja' if r['sha256'] else 'NEIN'} | {r['url'][:110]} | {reach(r['url'])}"
        x=""
        if c["type"]=="auto_link":
            try: x=" GEFUNDEN: "+", ".join(sorted(f["name"] for f in S.find_images(c["url"]))[:14])
            except Exception: pass
        elif c["type"]!="fedora_json":
            try: x=" TEXT: "+re.sub(r"\s+"," ",S.http_get(c.get("sums_url") or c["index_url"] if c["type"]=="sums_file" else c["index_url"])[0])[:300]
            except Exception as e: x=" "+str(e)[:150]
        out.append(f"FEHL {pid} [{n}] {r['note'][:150]}{x}")
    return "\n".join(out)
for a,rx in(("https://www.hirensbootcd.org/download/",r'(?i).{60}(?:\.iso|sha-?256|version|v1\.0).{100}'),("https://www.memtest86.com/download.htm",r'(?i).{60}(?:usb\.zip|usb\.tar|\bv?1[0-9]\.[0-9]).{80}'),("https://www.memtest86.com/whats-new.html",r'(?i).{30}version.{60}')):
    try:
        t,f=S.http_get(a); print('### SEITE',f,len(t)); [print('### ..',re.sub(r'\s+',' ',m)) for m in re.findall(rx,re.sub(r'\s+',' ',t))[:12]]
    except Exception as e: print('### SEITE',e)
cat=[(p["id"],p["name"],p["folder"],[p["check"]]) for p in S.load_catalog() if p["check"]["type"] not in("manual","fedora_json")]
with ThreadPoolExecutor(8) as ex:
    print("### NEU"); [print(x) for x in ex.map(one,C)]
    print("### VORHANDEN"); [print(x) for x in ex.map(one,cat)]
j=json.loads(S.http_get("https://fedoraproject.org/releases.json")[0]); print("### FEDORA",sorted({(e.get("variant"),e.get("link","").rsplit("/",1)[-1]) for e in j if e.get("arch")=="x86_64" and "KDE" in json.dumps(e)})[:12])
