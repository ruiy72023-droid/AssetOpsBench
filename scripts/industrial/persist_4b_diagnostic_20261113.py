"""Copy completed diagnostic evidence and verify every file after persistence."""
import argparse,json,shutil
from pathlib import Path
from local_4b_identity import sha


def main():
    p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--output',required=True);p.add_argument('--include-checkpoints',action='store_true');a=p.parse_args()
    source=Path(a.source).resolve();out=Path(a.output).resolve()
    assert source.is_relative_to(Path('/opt/industrial-training')) and (source/'result.json').is_file()
    assert out.is_relative_to(Path('/opt/data/private/AssetOpsBench/artifacts/industrial'))
    out.mkdir(parents=True,exist_ok=False);files={};total=0
    for path in sorted(source.rglob('*')):
        relative=path.relative_to(source)
        if not path.is_file() or (not a.include_checkpoints and 'checkpoints' in relative.parts):continue
        assert not path.is_symlink()
        target=out/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
        digest=sha(path);assert sha(target)==digest
        files[str(relative)]={'sha256':digest,'bytes':target.stat().st_size};total+=target.stat().st_size
    report={'status':'verified','source':str(source),'source_result_sha256':sha(source/'result.json'),'all_files_read_back':True,
            'native_checkpoints_included':a.include_checkpoints,'files':files,'bytes':total,
            'scope':'Diagnostic evidence only. No checkpoint may initialize formal SFT.'}
    (out/'persistent_backup.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':'verified','files':len(files),'bytes':total,'output':str(out)}),flush=True)
if __name__=='__main__':main()
