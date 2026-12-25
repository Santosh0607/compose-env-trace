"""Compare synthetic default expressions to Docker Compose config. No real input or engine."""
import argparse
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import compose_env_trace as c

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--standalone')
    args=p.parse_args()
    exe=shutil.which(args.standalone or 'docker')
    if not exe:
        print('UNEXECUTED: Compose executable unavailable')
        return 77
    argv=[str(Path(exe).resolve())]+([] if args.standalone else ['compose'])
    with tempfile.TemporaryDirectory() as td:
        d=Path(td)
        env={'PATH':os.defpath,'HOME':td,'DOCKER_CONFIG':str(d/'no-config'),'DOCKER_HOST':'unix://'+str(d/'no-sock'),'LC_ALL':'C'}
        def run(cmd):
            r=subprocess.run(argv+cmd,env=env,cwd=d,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=20)
            if r.returncode: raise RuntimeError('renderer failed (raw output not logged)')
            return r.stdout
        version=run(['version','--short']).strip()
        cases=list(itertools.product(('-',':-'),('','fixture_default'),(None,'','fixture_input'),('','"')))
        # YAML 1.1/1.2-looking words, punctuation, and maximum bounded length.
        cases+=list(itertools.product(('-',':-'),('null','OFF','true','0','01','.inf','2026-12-25','-1','blue,red','@path','a/b+c','x'*128),(None,),('','"')))
        lines=['services:','  db:','    image: busybox','    environment:'];inputs=[];expected=[]
        for i,(op,word,inp,q) in enumerate(cases):
            key='V'+str(i);src='IN'+str(i);lines+=['      '+key+': '+q+'${'+src+op+word+'}'+q]
            if inp is not None:inputs += [src+'='+inp]
            used=inp is None or (op==':-' and inp=='')
            expected.append((key,word if used else inp,used))
        yaml='\n'.join(lines)+'\n';envfile='\n'.join(inputs)+'\n'
        (d/'compose.yaml').write_text(yaml);(d/'input.env').write_text(envfile)
        rendered=json.loads(run(['-p','defaultdemo','--env-file','input.env','-f','compose.yaml','config','--format','json']))['services']['db']['environment']
        for key,want,used in expected:
            rep=c.trace('db',key,yaml,[],[envfile],None)
            if rendered.get(key)!=want or not isinstance(rendered.get(key),str) or rep['result']!=('nonempty' if want else 'empty') or rep['interpolation']['default_used']!=used:
                print('FAIL synthetic fixture '+key);return 1
        print('Docker Compose '+version+': '+str(len(expected))+' synthetic expressions matched; raw values and renderer output were not logged.')
        return 0

if __name__=='__main__':
    raise SystemExit(main())
