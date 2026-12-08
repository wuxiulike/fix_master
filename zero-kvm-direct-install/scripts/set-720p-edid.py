import hashlib,json,subprocess,tempfile,time
from pathlib import Path
v=['/usr/bin/v4l2-ctl','-d','/dev/v4l-subdev0']
source=Path('/usr/local/share/zero-kvm/two-lane.edid')
original=bytes.fromhex(source.read_text())
assert len(original)==256 and original[128]==2
base=bytearray(original[:128]);timing=base[54:72]
width=timing[2]+((timing[4]&240)<<4);height=timing[5]+((timing[7]&240)<<4)
assert (width,height)==(1280,720)
base[35:38]=bytes(3);base[38:54]=b'\x01\x01'*8
base[72:90]=b'\x00\x00\x00\x10'+bytes(14)
base[127]=(-sum(base[:127]))%256
old_cta=original[128:256];pos=4;vendor=None
while pos<old_cta[2]:
    n=1+(old_cta[pos]&31);item=old_cta[pos:pos+n]
    if item[0]>>5==3 and item[1:4]==b'\x03\x0c\x00':vendor=item
    pos+=n
assert vendor is not None
blocks=b'\x41\x84'+vendor
cta=bytearray(128);cta[:4]=bytes([2,3,4+len(blocks),0]);cta[4:4+len(blocks)]=blocks
cta[127]=(-sum(cta[:127]))%256
candidate=bytes(base+cta)
assert len(candidate)==256 and sum(candidate[:128])%256==sum(candidate[128:])%256==0
before=subprocess.run(v+['--get-edid=pad=0,format=raw'],capture_output=True,check=True,timeout=7).stdout
assert before==original
with tempfile.TemporaryDirectory(prefix='fixmaster-edid-') as t:
    p=Path(t)/'720p.edid';p.write_bytes(candidate)
    try:
        subprocess.run(v+[f'--set-edid=pad=0,format=raw,file={p}'],check=True,capture_output=True,timeout=7)
        loaded=subprocess.run(v+['--get-edid=pad=0,format=raw'],capture_output=True,check=True,timeout=7).stdout
        assert loaded==candidate
    except BaseException:
        subprocess.run(v+[f'--set-edid=pad=0,file={source}'],check=True,capture_output=True,timeout=7)
        raise
print(json.dumps({'edid':'720p','sha256':hashlib.sha256(candidate).hexdigest(),'verified':True}))
