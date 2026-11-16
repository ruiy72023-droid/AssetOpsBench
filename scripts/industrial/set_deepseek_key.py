"""Store DeepSeek-only credential privately; no API request or authorization change."""
import argparse
import getpass
import os
from pathlib import Path
import sys
import tempfile

KEY_PATH=Path('/opt/data/private/.config/deepseek/api_key')


def store_key(key,path=KEY_PATH):
    key=key.strip()
    if not key or any(c.isspace() for c in key):raise ValueError('Key 必须是非空、无空白的单行字符串。')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700);path.parent.chmod(0o700)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.key_',delete=False) as f:
            temp=Path(f.name);os.fchmod(f.fileno(),0o600)
            f.write((key+'\n').encode());f.flush();os.fsync(f.fileno())
        if temp.read_bytes()!=(key+'\n').encode():raise OSError('credential readback mismatch')
        os.replace(temp,path);temp=None
    finally:
        if temp is not None:temp.unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');a=parser.parse_args()
    if a.check:
        exists=KEY_PATH.is_file();s=KEY_PATH.stat() if exists else None
        print({'path':str(KEY_PATH),'exists':exists,'nonempty':bool(s and s.st_size),
            'private_permissions':bool(s and not s.st_mode & 0o077),
            'environment_override_present':bool(os.getenv('DEEPSEEK_API_KEY')),'api_requests':0})
        return
    if not sys.stdin.isatty():raise SystemExit('请在交互终端运行，以隐藏方式输入 Key；不要将 Key 放进命令行。')
    try:store_key(getpass.getpass('DeepSeek API Key（输入不显示）: '))
    except ValueError as e:raise SystemExit(str(e))
    except OSError:raise SystemExit('写入失败，未替换原文件；请检查存储配额和目录权限。')
    print(f'已保存到 {KEY_PATH}（0600）。未发送API请求，未修改付费开关或预算。')


if __name__=='__main__':main()
