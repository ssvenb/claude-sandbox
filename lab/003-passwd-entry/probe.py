"""ASM-03 probe: pwd.getpwuid of the current uid, then token-auth's own _user() taken from the plugin file
(plugins/token-auth/plugin.py, mounted read-only at /plugin.py), then whether ssh starts."""
import ast, os, pwd, subprocess, sys
try:
    e = pwd.getpwuid(os.getuid())
    print(f"  pwd.getpwuid({os.getuid()}) -> name={e.pw_name} home={e.pw_dir}")
except KeyError as err:
    print(f"  pwd.getpwuid({os.getuid()}) -> KeyError {err}")
src = open("/plugin.py").read()
fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "_user")
ns = {"os": os}
exec(compile(ast.Module([fn], []), "plugin.py:_user", "exec"), ns)
print(f"  token-auth _user() -> {ns['_user']()!r}")
r = subprocess.run(["ssh", "-V"], capture_output=True, text=True)
print(f"  ssh -V -> exit {r.returncode}: {r.stderr.strip()}")
sys.stdout.flush()
# A child started with an environment of its own (as jobs.run and the session daemon start theirs): LD_PRELOAD and
# NSS_WRAPPER_* do not reach it unless named.
r = subprocess.run(["ssh", "-V"], capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
print(f"  ssh -V, clean env -> exit {r.returncode}: {r.stderr.strip()}")
