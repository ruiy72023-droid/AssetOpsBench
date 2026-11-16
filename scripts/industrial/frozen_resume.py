"""Resume an immutable batch using its archived driver/runtime, not edited code."""
import hashlib,json,tarfile
from pathlib import Path


def prepare(batch,release_root):
    batch=Path(batch);protocol=json.loads((batch/'protocol.json').read_text());archive=batch/'source_bundle.tar.gz'
    from industrial_agent.api_config import provenance
    if protocol.get('api') != provenance():
        raise ValueError('old remote API protocol retired; frozen sources remain offline evidence only; create a new controlled protocol')
    identity=hashlib.sha256(archive.read_bytes()).hexdigest();target=Path(release_root)/identity
    if not (target/'VERIFIED.json').exists():
        target.mkdir(parents=True,exist_ok=True)
        with tarfile.open(archive,'r:gz') as tar:
            for member in tar:
                name=Path(member.name)
                if name.is_absolute() or '..' in name.parts or not member.isfile():raise ValueError('unsafe source archive entry')
                expected=protocol['source_hashes'].get(member.name)
                if expected and hashlib.sha256(tar.extractfile(member).read()).hexdigest()!=expected:raise ValueError('frozen runtime source mismatch')
            tar.extractall(target,filter='data')
        driver=target/'scripts/industrial/run_benchmark.py'
        # The source bundle can include a newer copied driver after an additive
        # compatibility change; the exact launched driver is retained separately.
        saved=batch/'runner_source.py'
        if hashlib.sha256(saved.read_bytes()).hexdigest()!=protocol['driver_sha256']:raise ValueError('saved launched driver mismatch')
        driver.write_bytes(saved.read_bytes())
        for name,expected in protocol['source_hashes'].items():
            if hashlib.sha256((target/name).read_bytes()).hexdigest()!=expected:raise ValueError('missing frozen source')
        (target/'VERIFIED.json').write_text(json.dumps({'archive_sha256':identity,'driver_sha256':protocol['driver_sha256']}))
    return target,target/'scripts/industrial/run_benchmark.py'
