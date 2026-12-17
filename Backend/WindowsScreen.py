"""Windows UI Automation for controls and Windows OCR for pixels, in memory."""
import asyncio
import os
from contextlib import contextmanager

from Backend.LiveScreen import Control
from Backend.Tasks import checkpoint

ROLES = {"Button", "Hyperlink", "MenuItem", "TabItem", "CheckBox", "RadioButton",
         "ListItem", "TreeItem", "ComboBox", "SplitButton", "Edit"}


async def recognize(image, origin=(0, 0)):
    from winrt.windows.graphics.imaging import BitmapPixelFormat, BitmapAlphaMode, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    engine = OcrEngine.try_create_from_user_profile_languages()
    if not engine:
        raise RuntimeError("Install a Windows OCR language pack to read this window.")
    width, height = image.size
    limit = OcrEngine.max_image_dimension
    image = image.convert("L")
    image.thumbnail((limit, limit))
    sx, sy = width / image.width, height / image.height
    with DataWriter() as writer, SoftwareBitmap(BitmapPixelFormat.GRAY8, image.width, image.height,
                                                BitmapAlphaMode.IGNORE) as bitmap:
        writer.write_bytes(image.tobytes())
        bitmap.copy_from_buffer(writer.detach_buffer())
        result = await engine.recognize_async(bitmap)
    lines = []
    for line in result.lines:
        checkpoint()
        rects = [w.bounding_rect for w in line.words]
        if rects and line.text.strip():
            bounds = (origin[0] + round(min(r.x for r in rects) * sx),
                      origin[1] + round(min(r.y for r in rects) * sy),
                      origin[0] + round(max(r.x + r.width for r in rects) * sx),
                      origin[1] + round(max(r.y + r.height for r in rects) * sy))
            lines.append(Control(line.text.strip(), "OCR", bounds))
    return lines


@contextmanager
def apartment():
    import pythoncom
    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
    except pythoncom.com_error as exc:
        if exc.hresult != -2147417850:  # RPC_E_CHANGED_MODE, already initialized as STA
            raise
        yield
    else:
        try:
            yield
        finally:
            pythoncom.CoUninitialize()


class WindowsScreen:
    def available(self, hwnd):
        import win32gui
        import win32process
        return (win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd)
                and not win32gui.IsIconic(hwnd)
                and win32process.GetWindowThreadProcessId(hwnd)[1] != os.getpid())

    def read(self, hwnd):
        import win32gui
        from PIL import ImageGrab
        checkpoint()
        origin = win32gui.GetWindowRect(hwnd)[:2]
        with apartment(), ImageGrab.grab(window=hwnd) as image:
            checkpoint()
            return asyncio.run(recognize(image, origin))

    def _items(self, hwnd):
        # One cached COM query avoids repeated cross-process calls per property.
        from pywinauto.uia_defines import IUIA
        import win32gui
        api = IUIA()
        dll = api.UIA_dll
        cache = api.iuia.CreateCacheRequest()
        for prop in ("ControlType", "IsOffscreen", "IsEnabled", "IsPassword", "Name", "BoundingRectangle"):
            cache.AddProperty(getattr(dll, "UIA_" + prop + "PropertyId"))
        root = api.iuia.ElementFromHandle(hwnd)
        elements = root.FindAllBuildCache(dll.TreeScope_Descendants, api.true_condition, cache)
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        for i in range(min(elements.Length, 2500)):
            checkpoint()
            item = elements.GetElement(i)
            role = api.known_control_type_ids.get(item.CachedControlType)
            if role not in ROLES or item.CachedIsOffscreen or not item.CachedIsEnabled or item.CachedIsPassword:
                continue
            name = " ".join((item.CachedName or "").split())
            r = item.CachedBoundingRectangle
            if not name or not (left <= (r.left+r.right)/2 < right and top <= (r.top+r.bottom)/2 < bottom):
                continue
            if r.right <= r.left or r.bottom <= r.top:
                continue
            yield Control(name[:120], role, (r.left, r.top, r.right, r.bottom), tuple(item.GetRuntimeId())), item

    def controls(self, hwnd):
        with apartment():
            return sorted((c for c, _ in self._items(hwnd)), key=lambda c: (c.bounds[1], c.bounds[0]))

    def activate(self, hwnd, selected):
        import win32gui
        with apartment():
            from pywinauto.uia_defines import IUIA
            dll = IUIA().UIA_dll
            for control, item in self._items(hwnd):
                if control != selected:
                    continue
                if (win32gui.GetForegroundWindow() != hwnd or not item.CurrentIsEnabled
                        or item.CurrentIsOffscreen or item.CurrentIsPassword):
                    break
                checkpoint()
                if control.role == "Edit":
                    item.SetFocus()
                    return
                # Invoke the validated element itself. Never click stale coordinates.
                for pattern, method in (("Invoke", "Invoke"), ("Toggle", "Toggle"),
                                        ("SelectionItem", "Select"), ("ExpandCollapse", "Expand")):
                    ptr = item.GetCurrentPattern(getattr(dll, "UIA_" + pattern + "PatternId"))
                    if ptr:
                        interface = ptr.QueryInterface(getattr(dll, "IUIAutomation" + pattern + "Pattern"))
                        checkpoint()
                        getattr(interface, method)()
                        return
                raise RuntimeError("That app requires a physical click. Use the mouse grid.")
        raise RuntimeError("The window changed. Ask to show labels again.")
