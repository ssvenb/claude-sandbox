"""What the server holds while it runs, shared by everything in it: its sessions, what each project's
plugins last said, the lock over both, and where the page was last opened.
"""
import threading

# Where the page was last opened (http://<Host>), from the last request guard() let in: the address
# web_on_status is told a session's page by (on_status()).
page_origin = None
sessions = {}
described = {}  # project → what describe() last said about it
role_status = {}  # (project, role) → (its files' times, its web_on_status commands): status_commands()
lock = threading.RLock()  # guards `sessions` and every session's events/listeners/exit
