#!/usr/bin/env python3
"""Change an object dependency only when compiler/flags actually change."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

output, compiler, cflags, ldflags = sys.argv[1:]
binary = Path(shutil.which(compiler) or compiler).resolve()
record = {'compiler': str(binary),
          'compiler_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(),
          'version': subprocess.check_output([str(binary), '--version'], text=True).splitlines()[0],
          'cflags': cflags, 'ldflags': ldflags}
content = json.dumps(record, indent=2) + '\n'
output = Path(output)
if not output.exists() or output.read_text() != content:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix('.tmp')
    temporary.write_text(content)
    temporary.replace(output)
