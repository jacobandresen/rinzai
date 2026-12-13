"""Character -> (QEMU qcode, shift) tables for typing through a virtual keyboard.

Keys are physical, so the table must match the layout the guest's compositor uses.
"""


def _base():
    m = {" ": ("spc", False), "\n": ("ret", False), "\t": ("tab", False)}
    for c in "abcdefghijklmnopqrstuvwxyz":
        m[c] = (c, False)
        m[c.upper()] = (c, True)
    for c in "0123456789":
        m[c] = (c, False)
    return m


US = _base()
US.update({
    ".": ("dot", False), ">": ("dot", True), ",": ("comma", False), "<": ("comma", True),
    ";": ("semicolon", False), ":": ("semicolon", True), "'": ("apostrophe", False),
    '"': ("apostrophe", True), "-": ("minus", False), "_": ("minus", True),
    "=": ("equal", False), "+": ("equal", True), "/": ("slash", False), "?": ("slash", True),
    "[": ("bracket_left", False), "{": ("bracket_left", True),
    "]": ("bracket_right", False), "}": ("bracket_right", True),
    "\\": ("backslash", False), "|": ("backslash", True), "`": ("grave_accent", False),
    "~": ("grave_accent", True), "!": ("1", True), "@": ("2", True), "#": ("3", True),
    "$": ("4", True), "%": ("5", True), "^": ("6", True), "&": ("7", True), "*": ("8", True),
    "(": ("9", True), ")": ("0", True),
})

# Danish pc105.
DK = _base()
DK.update({
    ".": ("dot", False), ":": ("dot", True), ",": ("comma", False), ";": ("comma", True),
    "-": ("slash", False), "_": ("slash", True), "/": ("7", True), "!": ("1", True),
    '"': ("2", True), "#": ("3", True), "%": ("5", True), "&": ("6", True), "(": ("8", True),
    ")": ("9", True), "=": ("0", True), "+": ("minus", False), "?": ("minus", True),
    "æ": ("semicolon", False), "Æ": ("semicolon", True), "ø": ("apostrophe", False),
    "Ø": ("apostrophe", True), "å": ("bracket_left", False), "Å": ("bracket_left", True),
})

LAYOUTS = {"us": US, "dk": DK}


def get(name):
    try:
        return LAYOUTS[name]
    except KeyError:
        raise ValueError(f"unknown keymap {name!r} (known: {', '.join(sorted(LAYOUTS))})") from None
