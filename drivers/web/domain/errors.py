"""What a request can ask that does not hold, the driver interface's of the settings: what it names is not there (NotFound: 404), or does not fit
the state it finds (an ended session, a name taken; Conflict: 409)."""
from interfaces.driver.host.settings import Conflict, NotFound  # noqa: F401
