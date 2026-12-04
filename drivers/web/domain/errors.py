"""What a request can ask that does not hold: what it names is not there, or not now."""



class NotFound(ValueError):
    """What a request names is not there: 404."""


class Conflict(ValueError):
    """What a request asks does not fit the state it finds (an ended session, a name taken): 409."""
