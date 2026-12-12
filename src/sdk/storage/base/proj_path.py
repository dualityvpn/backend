_PROJ_ROOT: str | None = None


def set_proj_root(root: str):
    global _PROJ_ROOT
    _PROJ_ROOT = root


def _get_proj_root() -> str:
    global _PROJ_ROOT
    if not _PROJ_ROOT:
        raise RuntimeError("Unable to create SSL connection with cert path being not absolute without proj root")
    return _PROJ_ROOT
