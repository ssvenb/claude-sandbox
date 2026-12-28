#!/usr/bin/env python3
"""The stand-in's models (agent.json "models"): two of them with a token, an error without."""
import json
import os

if os.environ.get("AN_AGENT_AUTH"):
    print(json.dumps({"models": [{"id": "large", "name": "Large"}, {"id": "small", "name": "Small"}]}))
else:
    print(json.dumps({"error": "no token to list them with"}))
