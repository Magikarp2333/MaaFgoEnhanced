"""Common MXU entry point for packaged builds and local source installs."""


def configure_agent(interface, platform, *, python=None):
    if python is None:
        if platform.startswith("win"):
            python = "./python/python.exe"
        elif platform == "darwin":
            python = "./python/bin/python3"
        else:
            python = "python3"
    interface["agent"].update(child_exec=python, child_args=["-u", "./agent/main.py"])
