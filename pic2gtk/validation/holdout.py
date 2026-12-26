"""Freeze an externally selected, family-labelled real PNG cohort before fitting.
No automatic claim that files are unseen. No selection using reconstruction loss.
"""
import argparse, io, re
from pathlib import Path
from PIL import Image
from pic2gtk.core.atomic_io import atomic
from pic2gtk.core.integrity import digest,load,sha,encode,require
from pic2gtk.rendering.pixels import premultiply
from pic2gtk.core.paths import safe_output
from pic2gtk.storage.frame_codec import pack_frame,unpack_frame


def known_targets():
    return set()  # No preloaded donor assets are distributed.


def freeze(source,output,attestation):
    source=Path(source).resolve();out=safe_output(output)
    require(source.is_dir() and not out.is_relative_to(source) and not source.is_relative_to(out),'separate input/output')
    require(not any(out.iterdir()),'holdout output must be empty')
    require(attestation.strip() and len(attestation)<=1000,'document independent selection and family grouping')
    rows=[];seen=set();known=known_targets()
    for p in sorted(source.rglob('*')):
        require(not p.is_symlink() and p.resolve().is_relative_to(source),'unsafe holdout path')
        if not p.is_file():continue
        rel=p.relative_to(source)
        require(len(rel.parts)==2 and p.suffix.lower()=='.png' and re.fullmatch(r'[A-Za-z0-9_-]{1,60}',rel.parts[0]),'input layout: family/image.png only')
        raw=p.read_bytes();require(len(raw)<=4*1024*1024,'PNG file bound')
        with Image.open(io.BytesIO(raw)) as im:
            require(im.format=='PNG' and 2<=im.width<=512 and 2<=im.height<=512,'PNG dimensions/format')
            target=premultiply(im.convert('RGBA'))
        h,w=target.shape[:2];key=sha(target.tobytes())
        require(target[...,3].any() and key not in seen and key not in known,'empty, duplicate or known donor image')
        seen.add(key)
        rows.append(dict(id='real-'+str(len(rows)).zfill(3),family=rel.parts[0],split='external-real',file=rel.as_posix(),raw_sha256=sha(raw),target_sha256=key,w=w,h=h,seed=127,start=None,target=pack_frame(target)))
    require(10<=len({r['family'] for r in rows}) and len(rows)<=60,'at least ten independent family labels; at most 60 assets')
    plan=dict(schema='rc4-p1-real-cohort-v1',attestation=attestation,scope='externally selected family-labelled PNGs; not proof of blindness or scalability',cases=rows)
    atomic(out/'cohort.json',dict(plan=plan,plan_sha256=sha(encode(plan))),new=True)
    print('FROZEN_REAL_COHORT',len(rows),len({r['family'] for r in rows}),digest(out/'cohort.json'),flush=True)


def read_cohort(path):
    path=Path(path).resolve();doc=load(path);p=doc['plan'];require(p['schema']=='rc4-p1-real-cohort-v1' and doc['plan_sha256']==sha(encode(p)),'cohort seal')
    rows=p['cases'];seen=set();ids=set();known=known_targets()
    require(10<=len({r['family'] for r in rows}) and len(rows)<=60 and bool(p['attestation'].strip()),'cohort size/provenance')
    for r in rows:
        require(re.fullmatch(r'real-[0-9]{3}',r['id']) is not None and r['id'] not in ids and r['split']=='external-real' and r['start'] is None,'cohort identity')
        f=unpack_frame(r['target']);key=sha(f.tobytes());require(f.shape==(r['h'],r['w'],4) and f[...,3].any() and key==r['target_sha256'] and key not in seen and key not in known,'cohort frame')
        seen.add(key);ids.add(r['id'])
    return p,digest(path)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source');p.add_argument('output');p.add_argument('--attestation',required=True);a=p.parse_args();freeze(a.source,a.output,a.attestation)
if __name__=='__main__':main()
