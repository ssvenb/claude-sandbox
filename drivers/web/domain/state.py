"""What the server holds while it runs, shared by everything in it: its sessions, what each project's
plugins last said, the lock over both, and where the page was last opened.
"""
import threading

# Where the page was last opened (http://<Host>), from the last request guard() let in: the address
# a plugin's status command (api.on_status) is told a session's page by (on_status()).
page_origin = None
sessions = {}
described = {}  # project → its view, as the polling service last pushed it (plugins.viewed)
watch = None  # the driver interface's views.Watch over every project, while plugins.watch() runs
lock = threading.RLock()  # guards `sessions` and what each one last said of itself (the mirror of the daemon's)
