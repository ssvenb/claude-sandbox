"""A stand-in token provider: tokens of the type a-token, each of which says for whom it was minted."""


def register(api):
    api.provide_token("a-token", mint, gives=lambda request: bool(request.env.get("A_TOKEN_AUTH")), answers=("repo", "all", "granted", "host"))


def mint(request):
    if not (auth := request.env.get("A_TOKEN_AUTH")):
        return None
    if request.which == "host":
        return request.env.get("A_TOKEN_HOST") or "tokens.example.com"
    token = f"token-of-{auth}-{request.which}-{'view' if request.without_role else 'run'}"
    return {"token": token, "reuse": 2400} if request.without_role else token
