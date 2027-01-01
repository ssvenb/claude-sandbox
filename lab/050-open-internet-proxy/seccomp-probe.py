"""Can this process install a seccomp filter with a user-notification listener? (the probe OpenShell's sandbox makes)"""
import ctypes, os, struct
libc = ctypes.CDLL(None, use_errno=True)
allow = struct.pack("HBBI", 0x06, 0, 0, 0x7FFF0000)  # BPF_RET, SECCOMP_RET_ALLOW
buf = ctypes.create_string_buffer(allow)
class Prog(ctypes.Structure): _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]
prog = Prog(1, ctypes.addressof(buf))
libc.prctl(38, 1, 0, 0, 0)  # PR_SET_NO_NEW_PRIVS
for name, flags in (("plain filter", 0), ("filter with a listener", 1 << 3)):
    r = libc.syscall(317, 1, flags, ctypes.byref(prog)); e = ctypes.get_errno() if r < 0 else 0
    print(f"{name}: {'ok, returned ' + str(r) if r >= 0 else 'errno %d %s' % (e, os.strerror(e))}")
