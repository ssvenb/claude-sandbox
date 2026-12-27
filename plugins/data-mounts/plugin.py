"""data-mounts' host side: give the project one persistent data directory, the same one every
session (DM-01, SEC-18):

    ~/.local/share/claude-sandbox/data/<project>, as the sandbox calls it, in its Docker volume  →  /data

The sandbox service names it after the project, makes it where it is missing and mounts it, a volume
(run.pass_data_dir, SBX-09): the plugin hands no host path and makes nothing (SVC-50). Read-write
unless the project sets .plugins["data-mounts"].readOnly = true (DM-02). Every sibling (the
dev-server demo, DEV-103) gets it read-only whatever readOnly says, from the sandbox service too.
A bad project name (DM-04) the service refuses, which stops the run.
"""
from common.host import say


def register(api):
    api.on_start(start)


def start(run):
    # What plugin_config printed "true" for, alone: JSON true or the string "true", never 1 (== True).
    read_only = run.config(".readOnly", False)
    read_only = read_only is True or read_only == "true"
    volume = run.pass_data_dir("/data", read_only)
    say(f"📁 data-mounts: {f'~/.local/share/claude-sandbox/{volume}' if volume else 'the project data directory'} → /data ({'ro' if read_only else 'rw'})")
