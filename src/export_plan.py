"""Export an existing local rehearsal plan; no speech, cloud API or media rendering."""
import argparse,json,sys
from pathlib import Path
from studio import ROOT,Studio
p=argparse.ArgumentParser();p.add_argument('id');p.add_argument('--workspace',type=Path,default=ROOT/'workspace');a=p.parse_args()
j=Studio(a.workspace).job(a.id)
if j['state']!='done':sys.exit('Local job must be complete.')
out=a.workspace/'plans'/j['id'];out.mkdir(parents=True,exist_ok=True)
def save(fn,body): (out/fn).write_text(body,encoding='utf-8')
save('plan.json',json.dumps(j,ensure_ascii=False,indent=2))
sh=j['checkpoints'][1]['shots'];fps=j['spec']['fps']
def ts(fr):
    ms=round(fr*1000/fps);h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000)
    return f'{h:02}:{m:02}:{s:02},{ms:03}'
save('shot-labels.srt','\n\n'.join(str(s['number'])+'\n'+ts(s['from_frame'])+' --> '+ts(s['until_frame'])+'\n'+s['description'] for s in sh)+'\n')
print(str(out))