"""Fixed HP owner-local custody layout. No provisioning or permission changes."""
from pathlib import PureWindowsPath
from .development_five_gates_v1 import require


def home(owner):
    require(owner["machine"].upper() == "HP", "HP_LAYOUT_MACHINE_REQUIRED")
    profile = PureWindowsPath(owner["profile"])
    require(profile.drive.upper() == "C:" and len(profile.parts) == 3
            and profile.parts[1].casefold() == "users"
            and profile.name.casefold() not in ("public", "default")
            and all(part.rstrip(" .") == part and not any(x in part for x in ':*?<>|"')
                    for part in profile.parts[1:]), "HP_LAYOUT_REGISTERED_PROFILE_REQUIRED")
    return profile / "MAW_Portable_Engineering_v1"


def interpreter(owner):
    return home(owner) / "python/Python312/python.exe"
