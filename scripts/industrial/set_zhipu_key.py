"""Store the configured Zhipu enterprise Coding Plan key without echo."""
import getpass
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from industrial_agent.api_config import KEY_PATH


def main():
    key = getpass.getpass('智谱企业 Coding Plan API Key（输入不显示）: ').strip()
    if not key or any(c.isspace() for c in key):
        raise SystemExit('未写入：Key 必须是非空、无空白的单行字符串。')
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    KEY_PATH.parent.chmod(0o700)
    fd = os.open(KEY_PATH, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.truncate(0)
        stream.write(key + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    print(f'已保存到 {KEY_PATH}（0600）。未发送请求，付费开关仍保持原状态。')


if __name__ == '__main__':
    main()
