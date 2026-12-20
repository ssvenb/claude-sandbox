"""ASM-20 (a): drivers/cli/main.py imported with this python3 alone (-I: no site-packages of the user, no
venv), as run.sh would exec it on a host without the checkout's venv. Prints what it loaded that is
neither the standard library nor the checkout.    imports.py CHECKOUT"""
import sys
from pathlib import Path

checkout = Path(sys.argv[1])
sys.path.insert(0, str(checkout / "drivers/cli"))
try:
    import main  # noqa: F401  drivers/cli/main.py: it puts the checkout's src/ on sys.path itself
except ImportError as e:
    print(f"    python {sys.version.split()[0]} at {sys.executable}: import FAILED: {e!r}")
    sys.exit(0)
if not hasattr(sys, "stdlib_module_names"):  # before 3.10: the check below has no list to go by
    print(f"    python {sys.version.split()[0]} at {sys.executable}: imported (no stdlib list before 3.10 to check the rest against)")
    sys.exit(0)
stdlib = set(sys.stdlib_module_names) | set(sys.builtin_module_names)
other = {}
for name, mod in list(sys.modules.items()):
    top = name.split(".")[0]
    f = getattr(mod, "__file__", None) or ""
    if top not in stdlib and top != "__main__" and not f.startswith(str(checkout)) and f:
        other[top] = f
print(f"    python {sys.version.split()[0]} at {sys.executable}: imported; "
      f"modules from neither the standard library nor the checkout: {other or 'none'}")
