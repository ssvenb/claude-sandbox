"""A second stand-in plugin's host side: a variable of its own, by which a test sees that it ran."""


def register(api):
    api.on_start(lambda run: run.pass_value("ANOTHER_PLUGIN", "1"))
