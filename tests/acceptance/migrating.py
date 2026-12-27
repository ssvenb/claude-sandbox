"""What moves an installation of an earlier version over to this one: what a user runs for it, named here alone, for the files that test an update and for no other (test_migration.py, test_migration_install_host.py, test_stack_update.py). Today that is install.sh and
install-host.sh themselves; the user has decided that it is to be a script of its own, at the repository's root, and the requirements for it are being written: then these functions change, and what the tests look at stays.

    moved_over(user, **env)     on a host of stand-ins (conftest.py's `user`): that command run, with `env` in its environment, as Host.run answers
    moved_over_there(host)      on a host of the test's own (stack_host.py), as NAME, once `install-host.sh` has run there
    set_up_by_root(host, …)     root's part of it, on a host of stand-ins (installers.py)"""
from __future__ import annotations


def moved_over(user, **env):
    return user.go(**env)


def moved_over_there(host):
    return host.install()


def set_up_by_root(host, *args, **how):
    return host.install_host(*args, **how)
