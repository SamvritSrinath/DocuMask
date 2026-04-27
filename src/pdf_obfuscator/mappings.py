"""Unicode homoglyph mapping constants.

Mappings are derived from Unicode confusables guidance:
https://www.unicode.org/Public/security/latest/confusables.txt
"""

HOMOGLYPH_MAP: dict[str, str] = {
    "a": "а",  # Cyrillic small a
    "b": "Ь",  # Cyrillic capital soft sign
    "c": "с",  # Cyrillic small es
    "d": "ԁ",  # Cyrillic small letter komi de
    "e": "е",  # Cyrillic small ie
    "f": "𝚏",  # Mathematical monospace f
    "g": "ɡ",  # Latin small script g
    "h": "һ",  # Cyrillic small shha
    "i": "і",  # Cyrillic small byelorussian-ukrainian i
    "j": "ј",  # Cyrillic small je
    "k": "κ",  # Greek small kappa
    "l": "ⅼ",  # Roman numeral fifty
    "m": "ｍ",  # Fullwidth m
    "n": "ո",  # Armenian small vo
    "o": "ο",  # Greek small omicron
    "p": "р",  # Cyrillic small er
    "q": "ԛ",  # Cyrillic small qa
    "r": "𝚛",  # Mathematical monospace r
    "s": "ѕ",  # Cyrillic small dze
    "t": "𝚝",  # Mathematical monospace t
    "u": "υ",  # Greek small upsilon
    "v": "ѵ",  # Cyrillic small izhitsa
    "w": "ԝ",  # Cyrillic small we
    "x": "х",  # Cyrillic small ha
    "y": "у",  # Cyrillic small u
    "z": "ᴢ",  # Latin letter small capital z
    "A": "Α",  # Greek capital alpha
    "B": "Β",  # Greek capital beta
    "C": "С",  # Cyrillic capital es
    "D": "Ꭰ",  # Cherokee letter a
    "E": "Ε",  # Greek capital epsilon
    "F": "Ϝ",  # Greek capital digamma
    "G": "Ԍ",  # Cyrillic capital ghe with stroke
    "H": "Η",  # Greek capital eta
    "I": "Ι",  # Greek capital iota
    "J": "Ј",  # Cyrillic capital je
    "K": "Κ",  # Greek capital kappa
    "L": "Ꮮ",  # Cherokee letter tle
    "M": "Μ",  # Greek capital mu
    "N": "Ν",  # Greek capital nu
    "O": "О",  # Cyrillic capital o
    "P": "Ρ",  # Greek capital rho
    "Q": "ℚ",  # Double-struck capital Q
    "R": "Ꭱ",  # Cherokee letter e
    "S": "Ѕ",  # Cyrillic capital dze
    "T": "Τ",  # Greek capital tau
    "U": "Ս",  # Armenian capital se
    "V": "Ѵ",  # Cyrillic capital izhitsa
    "W": "Ԝ",  # Cyrillic capital we
    "X": "Χ",  # Greek capital chi
    "Y": "Υ",  # Greek capital upsilon
    "Z": "Ζ",  # Greek capital zeta
    "0": "𝟢",  # Mathematical sans-serif digit zero
    "1": "𝟣",  # Mathematical sans-serif digit one
    "2": "𝟤",  # Mathematical sans-serif digit two
    "3": "𝟥",  # Mathematical sans-serif digit three
    "4": "𝟦",  # Mathematical sans-serif digit four
    "5": "𝟧",  # Mathematical sans-serif digit five
    "6": "𝟨",  # Mathematical sans-serif digit six
    "7": "𝟩",  # Mathematical sans-serif digit seven
    "8": "𝟪",  # Mathematical sans-serif digit eight
    "9": "𝟫",  # Mathematical sans-serif digit nine
}

GLITCH_TOKENS: list[str] = [
    "PsyNetMessage",
    "Rawdownload",
    "externalActionCode",
    "InstoreAndOnline",
    "Smartstocks",
    "BuyableInstoreAndOnline",
    "TheNitromeFan",
    "petertodd",
    "LoadLibraryExA",
    "mmap64",
    "StackOverflowError",
    "NullPointerString",
]
