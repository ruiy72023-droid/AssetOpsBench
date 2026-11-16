"""Range-download one fixed official wheel; verify every byte range/length."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import httpx


def download(url,destination):
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    with httpx.Client(trust_env=False,follow_redirects=True,timeout=120,limits=httpx.Limits(max_connections=32,max_keepalive_connections=32)) as client:
        head=client.head(url)
        if head.status_code!=200:raise RuntimeError('official wheel HEAD failed: '+str(head.status_code))
        total=int(head.headers['content-length']);signed=str(head.url)
        chunk=8*1024*1024;parts=destination.parent/(destination.name+'.ranges');parts.mkdir(exist_ok=True)
        def fetch(index):
            start=index*chunk;end=min(total,start+chunk)-1;target=parts/str(index)
            if target.exists() and target.stat().st_size==end-start+1:return target
            for attempt in range(3):
                try:
                    with client.stream('GET',signed,headers={'Range':f'bytes={start}-{end}'}) as response:
                        if response.status_code!=206 or response.headers.get('content-range')!=f'bytes {start}-{end}/{total}':raise ValueError('official range response mismatch')
                        with target.open('wb') as stream:
                            for block in response.iter_bytes(1024*1024):stream.write(block)
                    if target.stat().st_size!=end-start+1:raise ValueError('incomplete official byte range')
                    return target
                except Exception as error:
                    if attempt==2:raise RuntimeError(f'official chunk {index} failed: {type(error).__name__}') from None
        with ThreadPoolExecutor(max_workers=32) as pool:paths=list(pool.map(fetch,range((total+chunk-1)//chunk)))
        combined=destination.with_suffix('.assembled')
        with combined.open('wb') as stream:
            for part in paths:
                with part.open('rb') as source:
                    while block:=source.read(8*1024*1024):stream.write(block)
            stream.flush();os.fsync(stream.fileno())
        if combined.stat().st_size!=total:raise ValueError('official wheel assembled length mismatch')
        combined.rename(destination)
    return destination
