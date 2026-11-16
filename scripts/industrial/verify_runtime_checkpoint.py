"""Stream-verify immutable recovery archive; never extract or overwrite files."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--snapshot',required=True);args=parser.parse_args()
    root=Path(args.snapshot);outer=json.loads((root/'manifest.json').read_text());archive=root/outer['archive']
    h=hashlib.sha256()
    with archive.open('rb') as stream:
        while block:=stream.read(8*1024*1024):h.update(block)
    if h.hexdigest()!=outer['sha256']:raise ValueError('archive checksum mismatch')
    hashes={};manifest=None
    with tarfile.open(archive,'r|gz') as tar:
        for member in tar:
            parts=PurePosixPath(member.name).parts
            if not parts or parts[0]!='checkpoint' or '..' in parts or PurePosixPath(member.name).is_absolute():raise ValueError('unsafe archive path')
            if member.isdir():continue
            if not member.isfile():raise ValueError('archive links/devices are not supported')
            name='/'.join(parts[1:]);stream=tar.extractfile(member)
            if name=='manifest.json':manifest=json.load(stream);continue
            digest=hashlib.sha256()
            while block:=stream.read(8*1024*1024):digest.update(block)
            if name in hashes:raise ValueError('duplicate archive entry')
            hashes[name]=digest.hexdigest()
    if manifest is None:raise ValueError('missing file manifest')
    expected={f['path']:f['sha256'] for f in manifest['files']}
    if hashes!=expected:raise ValueError('file checksum/set mismatch')
    print(json.dumps({'archive_sha256':outer['sha256'],'verified_files':len(hashes),'registered_runs':len(manifest['runs']),'all_passed':True,'extracted':False}))


if __name__=='__main__':main()
