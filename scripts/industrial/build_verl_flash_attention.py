"""Build official FlashAttention for host glibc, using an isolated CUDA SDK.

No host driver, system libc, app/train environment or reference repo is changed.
Every NVIDIA component is checked against its official redistributable SHA256.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import time
import zipfile
import httpx

ROOT=Path(__file__).resolve().parents[2]
PYTHON='/opt/industrial-envs/env-verl/bin/python'


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while data:=f.read(8*1024*1024):h.update(data)
    return h.hexdigest()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=False)
    sdk=Path('/opt/industrial-toolchains/cuda-12.6.3');downloads=Path('/opt/industrial-toolchains/downloads');downloads.mkdir(parents=True,exist_ok=True)
    def event(kind,**fields):
        row={'at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'kind':kind,**fields}
        with (out/'events.jsonl').open('a') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
        print(json.dumps(row,ensure_ascii=False),flush=True)
    def run(name,command,env=None):
        event('command_started',stage=name,command=command)
        with (out/(name+'.log')).open('a') as f:result=subprocess.run(command,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT)
        event('command_finished',stage=name,returncode=result.returncode)
        if result.returncode:raise RuntimeError(name+' failed; see saved log')
    try:
        manifest_path=ROOT/'artifacts/industrial/verl_migration_20261104/cuda_12.6.3_redistrib_manifest.json';manifest=json.loads(manifest_path.read_text())
        def component(name):
            item=manifest[name]['linux-x86_64'];target=downloads/Path(item['relative_path']).name
            if not target.exists() or sha(target)!=item['sha256']:
                # NVIDIA's official regional CDN serves the same manifest-
                # checked archive; ranges avoid a slow single connection.
                url='https://developer.download.nvidia.cn/compute/cuda/redist/'+item['relative_path']
                if int(item['size'])>8*1024*1024:
                    from download_primary_wheel import download
                    download(url,target)
                else:
                    with httpx.stream('GET',url,trust_env=False,follow_redirects=True,timeout=300) as response:
                        response.raise_for_status()
                        with target.open('wb') as f:
                            for block in response.iter_bytes(1024*1024):f.write(block)
            if sha(target)!=item['sha256']:raise ValueError('official NVIDIA redistributable SHA mismatch: '+name)
            return name,target,item
        event('official_cuda_sdk_fetch_started',components=['cuda_nvcc','cuda_cudart','cuda_cccl'])
        with ThreadPoolExecutor(3) as pool:components=list(pool.map(component,['cuda_nvcc','cuda_cudart','cuda_cccl']))
        sdk.mkdir(parents=True,exist_ok=False);extract=downloads/'extracted_12.6.3';extract.mkdir(exist_ok=True)
        for name,archive,item in components:
            with tarfile.open(archive,'r:xz') as tar:tar.extractall(extract,filter='data')
            directory=extract/archive.name.removesuffix('.tar.xz')
            subprocess.run(['cp','-a','--',str(directory)+'/.',str(sdk)],check=True)
            event('official_cuda_component_verified',component=name,sha256=item['sha256'],version=manifest[name]['version'])
        # Torch CUDA headers also include cuBLAS/cuSPARSE/cuSOLVER headers.
        # Reuse the matching NVIDIA packages already installed in env-verl;
        # copy their headers into the isolated SDK, never alter those packages.
        nvidia=Path('/opt/industrial-envs/env-verl/lib/python3.10/site-packages/nvidia')
        headers=sorted(nvidia.glob('*/include'))
        for include in headers:subprocess.run(['cp','-a','--',str(include)+'/.',str(sdk/'include')],check=True)
        event('matching_torch_cuda_headers_copied',sources=[str(p) for p in headers])
        run('isolated_nvcc_version',[str(sdk/'bin/nvcc'),'--version'])
        # Inspect and fetch the exact official sdist, including its own cutlass
        # sources. This is not a patch of the framework or its training loss.
        with httpx.Client(trust_env=False,timeout=120) as client:
            metadata=client.get('https://pypi.org/pypi/flash-attn/2.8.3/json');metadata.raise_for_status()
            package=next(item for item in metadata.json()['urls'] if item['packagetype']=='sdist');sdist=downloads/package['filename']
            with client.stream('GET',package['url']) as response:
                response.raise_for_status()
                with sdist.open('wb') as f:
                    for block in response.iter_bytes(1024*1024):f.write(block)
        if sha(sdist)!=package['digests']['sha256']:raise ValueError('official FlashAttention source hash mismatch')
        save={'source_url':package['url'],'sha256':package['digests']['sha256'],'nvidia_manifest_sha256':sha(manifest_path),'system_glibc':'2.31','target':'RTX3090 sm86; compatible sm80 cubins','changes_to_system_libc_or_driver':False}
        (out/'source_manifest.json').write_text(json.dumps(save,indent=2))
        wheel_dir=Path('/opt/industrial-wheels/native_glibc231');wheel_dir.mkdir(exist_ok=True)
        build_env={**os.environ,'CUDA_HOME':str(sdk),'PATH':str(sdk/'bin')+':'+os.environ['PATH'],
                   'FLASH_ATTENTION_FORCE_BUILD':'TRUE','FLASH_ATTN_CUDA_ARCHS':'80','MAX_JOBS':'2','NVCC_THREADS':'2',
                   'OMP_NUM_THREADS':'2','TORCH_CUDA_ARCH_LIST':'8.6','UCX_VFS_ENABLE':'n'}
        run('native_wheel_build',[PYTHON,'-m','pip','wheel','--no-build-isolation','--no-deps','--wheel-dir',str(wheel_dir),str(sdist)],build_env)
        wheels=list(wheel_dir.glob('flash_attn-2.8.3*.whl'))
        if len(wheels)!=1:raise ValueError('native wheel identity ambiguous')
        wheel=wheels[0];so_dir=downloads/'native_so_audit';so_dir.mkdir(exist_ok=True);required=[]
        with zipfile.ZipFile(wheel) as archive:
            for name in archive.namelist():
                if name.endswith('.so'):
                    target=so_dir/Path(name).name;target.write_bytes(archive.read(name))
                    versions=subprocess.check_output(['readelf','--version-info',str(target)],text=True)
                    required += [tuple(map(int,match)) for match in re.findall(r'GLIBC_(\d+)\.(\d+)',versions)]
        if required and max(required)>(2,31):raise ValueError('native build still requires newer glibc')
        event('native_wheel_verified',sha256=sha(wheel),path=str(wheel),maximum_glibc=sorted(required)[-1] if required else None)
        # Remove only the incompatible package in the owned env-verl. Normal
        # install checks dependencies; the complete environment is checked next.
        run('remove_incompatible_prebuilt',[PYTHON,'-m','pip','uninstall','-y','flash-attn'])
        run('native_wheel_install',[PYTHON,'-m','pip','install',str(wheel)])
        run('pip_check',[PYTHON,'-m','pip','check'])
        run('runtime_audit',[PYTHON,'scripts/industrial/audit_verl_runtime.py','--output',str(out/'runtime_audit.json')],{**os.environ,'OMP_NUM_THREADS':'2','TOKENIZERS_PARALLELISM':'false','UCX_VFS_ENABLE':'n'})
        with (out/'environment.lock.txt').open('w') as f:subprocess.run([PYTHON,'-m','pip','freeze'],stdout=f,check=True)
        subprocess.run(['cp','--',str(wheel),str(out/wheel.name)],check=True)
        if sha(out/wheel.name)!=sha(wheel):raise ValueError('native wheel offline copy readback mismatch')
        event('native_verl_environment_ready',formal_industrial_sft=False,grpo_completed=False)
    except Exception as error:
        event('native_build_gate_failed',kind=type(error).__name__,reason=str(error));raise


if __name__=='__main__':main()
