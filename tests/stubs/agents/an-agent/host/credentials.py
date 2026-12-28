"""The stand-in's credential for its route through the credential proxy: an an-agent-token authentication, by its name (`credential`)."""


class Token:
    def __init__(self, options, core):
        self.core, self.name = core, options["credential"]
        self.headers()  # a missing entry stops the start

    def headers(self):
        return {"Authorization": f"Bearer {self.core.credential(self.name, ('an-agent-token',), {'an-agent-token': ['token']})['token']}"}

    def reuse(self):
        return {"seconds": 300}


def provider(options, core):
    return Token(options, core)
