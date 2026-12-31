"""Exercise the Excel importer with synthetic BIFF8 uploads."""

from base64 import b64decode
from zlib import decompress

import pytest
from django.core.exceptions import ValidationError

from config.club.import_tables import read_table

# Base64-encoded zlib payloads of xlwt 1.3.0 workbooks. Both contain one
# sheet and differ only in C3: the literal "=1+1" versus xlwt.Formula("1+1").
XLS_TEXT = (
    b"eNrtWE1oE0EUfrPJ5o82TWoqtEIJBau2JWwaxV7SVVGDB0MVwSJKTe0eSpukrOnBXqzWHAXBk+Kl"
    b"0IuXqhd/0IPePAgVPQiCmOjRk6DgIc32zdvZmGoODWjxZ74wb968ed/MZN/M25+XK+HS4r2uMvyA"
    b"YXBB1fKDp87GsPidRgiw37K46tQ+LJbEXwW/DwPpUeFx6wsvjyGPdxkUuOt+hhLgA5bTMAPpfM6I"
    b"biIO0BoyjK8hiZLBLbQEoZNW1U7yHMktJO+Q5xOS+8hylWQSfUvsFKzo6b4hsYtHlR7qCwIf9wFx"
    b"3pIlDh3wnO/ii9eY7avCfnMyM/1ndnS7W2AJMG4pI2eYmekSRDCAS/DVigJ8cU7q06i0b66dAdq/"
    b"rbd7G9ivK26AebDO0gYv8g3ptg/hkexM3ixU4AwlXL99MNOz2axhqgAHM4XZLNbpfGFyDhmapu0N"
    b"YBWPaYOxQU1LYCNlVt4bgRPG+YLtMMQdEjFtN3fYg7ZkvD8e4INTBgitywCtdDJaUE5AG+lhOh8h"
    b"zPGV259fHR0f0cfIMk9Z3743bKfVW3CJM5AcpB5XTfYRo5/kZRp1G+ldJCO4q7HuHekQyuEF8rlC"
    b"vb04T4LwWt9Rp+9Evfjp2MPu4kd9F+rLqfJcZPmNvgg9eNkmkM9/CzDABtjNGxyPdKdmIo+8I9n5"
    b"U07xKSGxdkvcANtgFQKkhknaLX51WK2liGvF2awBmxHbJfwZsd21Fmergq00YCvE9gh/OzLeWouz"
    b"eTyGlXa4z10xF35HACQkJCQkJCQkJP53MHpitZ/P+VOoKt4AvOK7ziqWqvxM8s/iOOTxV8AX00OQ"
    b"w9qEC03tn62gMmcstkGO872Q4yTObsIUjNM6pprev/gGx+r/z4aJoV93hJqdv9rMOn/z/GsULtRC"
)
XLS_FORMULA = (
    b"eNrtWE1oE0EU/maTzR9tmtRUaMUQClatJWwbxV7aqKjBg6GKqIigqc2htEnKmh7sxWrNURA8KV4K"
    b"vXipevEHPejNg1DRgyCIiR49CQqCadY3bzcx1Rwa0OLPfsm8efPmfTOzO/Nmdvf5UrA4f6erhB8w"
    b"DAcqhheuOpug5K0WAqB6w5BqNfdQMmz8VfB6aCJdKh62PnPLOZTzXYKC284nJIF3lE5iCslcNh1Z"
    b"Q+zhMaSEHMMQSYEbZPGjk0fVzvIMy3Usb7HnI5a72HKZ5RD5FsUJLMWTvYPWKj6udHOdH7Lde8x5"
    b"zZZ+dOCpXMXnrwjTV8VufTw1+WdWhJ0tWADNWyKdTeupySJCNIEL+GxEgE/VSH0cse1raxcg+5eV"
    b"dncD+1XFCczCOM0LvEAL8qvDDMIDmamcni/jKG+qHjMwk9OZTFpXgb2p/HSG8mQuPz5DTWiattNH"
    b"WX9UG4gOaFqMCgm9/DbtO5I+mzcdBqVDLKptlw47fHIr59APrAj9Vg6JFpJjaGM9yIERoDGUb358"
    b"cXB0JH6KLbM8KvNQ2CSvAwYuSAaR/VzjqMleZmxjeZFb3cB6F8sQLWfKe0Y6LGX/HPtc4toe6ifG"
    b"eBnfXKdvIb3w4dD9cOF9fCvpi4nSTGjxVXwe3XRIjRFf/ubQJ/rE9WsSD+LVXFgbyBuWnT9tJh4l"
    b"YI3dsE6+NizDx2qQpVmSd0fUSop1ryRbNGALZjssf8FsZ60k2arFVhqwFWa7LH9zZtw8axuppFgt"
    b"ywPYpLkRFvLvGFbacVeyaV/8Dh9s2LBhw4YNGzZs/I8Q/OBqPqbLh1HVehFwW991lilV7M8k/ywO"
    b"I0e/PL2Y7kOWch3nmlo/66GKaltilZzq90KJY9S7jgmM8jgmml6/9CIn6q9n1cTArwuhZvuvNDPO"
    b"39z/NzO51cA="
)


def test_xls_biff8_preserves_literal_text() -> None:
    assert read_table("members.xls", decompress(b64decode(XLS_TEXT))) == [
        ["Nummer", "Datum", "Notiz"],
        ["0007", "01.02.2003", "Grüße\nTest"],
        ["0008", "03.04.2005", "=1+1"],
    ]


def test_xls_biff8_rejects_formula_cells() -> None:
    content = decompress(b64decode(XLS_FORMULA))

    with pytest.raises(ValidationError) as error:
        read_table("members.xls", content)

    assert error.value.messages == ["Formeln sind in Excel-Dateien nicht erlaubt."]
