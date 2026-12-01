
from enum import IntEnum


class PermissionLevel(IntEnum):
    INDEPENDENT = 1
    CONFIRM = 2
    EXPLICIT_APPROVAL = 3


def is_authorized(level: PermissionLevel, *, approved: bool = False) -> bool:
    if not isinstance(level, PermissionLevel):
        return False

    if level == PermissionLevel.INDEPENDENT:
        return True

    return approved is True
