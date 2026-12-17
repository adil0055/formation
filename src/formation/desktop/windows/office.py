"""Excel and Word through their own object model, in the background.

UI Automation lets you set an Excel cell's value and reports success, but the
workbook never changes; and Word's page takes text only from the real
keyboard. Both apps publish their object model on their document window
(AccessibleObjectFromWindow with OBJID_NATIVEOM), the same way screen readers
reach it. Through it a cell gets its value or formula, and a document gets
its text, without focus, the keyboard or the mouse.
"""

from __future__ import annotations

import ctypes
import re
import threading
from typing import Any

from . import win32

OBJID_NATIVEOM = 0xFFFFFFF0
CELL = re.compile(r"^\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6})$")
_lock = threading.Lock()


BUSY = {-2147418111, -2147417846}  # RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER: a dialog is up or it is busy


def _retry(fn, seconds: float = 3.0):  # noqa: ANN001, ANN202
    """Office refuses calls while it is busy or a dialog is open: try again briefly."""
    import time

    from _ctypes import COMError

    deadline = time.monotonic() + seconds
    while True:
        try:
            return fn()
        except COMError as exc:
            if exc.hresult not in BUSY or time.monotonic() > deadline:
                raise
        except OSError:
            if time.monotonic() > deadline:  # the document window may still be loading
                raise
        time.sleep(0.25)


def _native(child: int) -> Any:
    import comtypes.client.dynamic
    from comtypes.automation import IDispatch

    ptr = ctypes.POINTER(IDispatch)()
    ctypes.oledll.oleacc.AccessibleObjectFromWindow(child, ctypes.c_ulong(OBJID_NATIVEOM), ctypes.byref(IDispatch._iid_), ctypes.byref(ptr))
    return comtypes.client.dynamic.Dispatch(ptr)


def _child(hwnd: int, cls: str) -> int:
    for child in win32.enum_children(hwnd):
        if win32.class_name(child) == cls:
            return child
    return 0


def is_excel(process: str) -> bool:
    return process.lower() == "excel.exe"


def is_word(process: str) -> bool:
    return process.lower() == "winword.exe"


def cell_address(name: str) -> str | None:
    m = CELL.match((name or "").strip().upper())
    return f"{m.group(1)}{m.group(2)}" if m else None


# --------------------------------------------------------------------- Excel
def excel_sheet(hwnd: int) -> Any:
    grid = _child(hwnd, "EXCEL7")
    if not grid:
        raise OSError("no Excel grid in this window")
    return _native(grid).ActiveSheet


def excel_write(hwnd: int, address: str, text: str, append: bool = False) -> str:
    """Put a value or formula (text starting with =) into a cell. Returns what the cell shows."""
    def write() -> str:
        cell = excel_sheet(hwnd).Range(address)
        value = ((cell.Formula or "") + text) if append else text
        cell.Formula = value
        return str(cell.Text)

    with _lock:
        return _retry(write)


def excel_read(hwnd: int, address: str) -> str:
    with _lock:
        cell = _retry(lambda: excel_sheet(hwnd).Range(address))
        shown, formula = str(cell.Text), str(cell.Formula or "")
    return f"{shown} (formula {formula})" if formula.startswith("=") else shown


# ---------------------------------------------------------------------- Word
def word_document(hwnd: int) -> Any:
    page = _child(hwnd, "_WwG")
    if not page:
        raise OSError("no Word page in this window")
    return _native(page).Document


def word_write(hwnd: int, text: str, append: bool = False) -> int:
    """Replace (or add to) the document's text. Returns its new length."""
    text = text.replace("\r\n", "\n").replace("\n", "\r")
    def write() -> int:
        doc = word_document(hwnd)
        if append:
            doc.Content.InsertAfter(text)
        else:
            doc.Content.Text = text
        return len(str(doc.Content.Text))

    with _lock:
        return _retry(write)


def word_read(hwnd: int) -> str:
    with _lock:
        return _retry(lambda: str(word_document(hwnd).Content.Text)).replace("\r", "\n").rstrip("\n")


def word_page(node_role: str, node_name: str) -> bool:
    """The element that stands for a Word document's text."""
    name = (node_name or "").lower()
    return node_role in {"document", "edit"} and (name.startswith("page ") and name.endswith(" content") or node_role == "document")
