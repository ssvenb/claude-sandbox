"""A run's plan, stood in for where a test's sessions are of no project there is: nothing is read, nothing refused."""
from interfaces.driver.host import runs, sessions


def stand_in(monkeypatch):
    """sessions.planned stood in for: `.asked` what each plan was asked of (runs.parse's options, its environment), `.demo` whether the runs have a
    demo, `.role` the one a run takes that names none; `.real` the function itself, for a test with projects of its own."""
    class Asked(list):
        demo, role = False, ""
    asked = Asked()
    asked.real = sessions.planned

    def planned(args, env):
        opts = runs.parse([str(a) for a in args])
        asked.append((opts, dict(env)))
        return {"run": {"env": {"SANDBOX_ROLE": opts["role"] or asked.role, "SANDBOX_DEMO": "1" if asked.demo else "0"}},
                "files": [], "paths": {}, "user": {}}, asked.demo
    monkeypatch.setattr(sessions, "planned", planned)
    return asked
