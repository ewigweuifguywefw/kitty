import os

_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cards", "profile_card.py")
with open(_path) as _f:
    exec(compile(_f.read(), _path, "exec"))
