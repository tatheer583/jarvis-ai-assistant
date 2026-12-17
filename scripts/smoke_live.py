"""Windows integration check using a disposable test window. No user apps, files or mic."""
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def sample_window():
    import win32api
    import win32con as wc
    import win32gui as gui

    def handler(hwnd, msg, wparam, lparam):
        if msg == wc.WM_COMMAND and wparam == 100:
            print("activated", flush=True)
            return 0
        if msg == wc.WM_DESTROY:
            gui.PostQuitMessage(0)
            return 0
        return gui.DefWindowProc(hwnd, msg, wparam, lparam)

    instance = win32api.GetModuleHandle(None)
    cls = gui.WNDCLASS()
    cls.hInstance = instance
    cls.lpszClassName = "JarvisSmoke"
    cls.hbrBackground = wc.COLOR_WINDOW + 1
    cls.lpfnWndProc = handler
    gui.RegisterClass(cls)
    hwnd = gui.CreateWindow(cls.lpszClassName, "Jarvis test window", wc.WS_OVERLAPPEDWINDOW,
                            150, 150, 440, 210, 0, 0, instance, None)
    button = gui.CreateWindow("Button", "Save document", wc.WS_CHILD | wc.WS_VISIBLE | wc.BS_PUSHBUTTON,
                              60, 45, 295, 64, hwnd, 100, instance, None)
    import win32ui
    font = win32ui.CreateFont({"name": "Arial", "height": 30})
    gui.SendMessage(button, wc.WM_SETFONT, font.GetSafeHandle(), 1)
    gui.ShowWindow(hwnd, wc.SW_SHOWNORMAL)
    gui.UpdateWindow(hwnd)
    print(hwnd, flush=True)
    gui.PumpMessages()


def check():
    import win32gui
    import win32process
    import queue
    import threading
    from Backend.WindowsScreen import WindowsScreen
    reader = WindowsScreen()
    with subprocess.Popen([sys.executable, "-B", __file__, "--sample"], stdout=subprocess.PIPE, text=True) as child:
        try:
            hwnd = int(child.stdout.readline())
            # The venv launcher can delegate to its base interpreter.
            import psutil
            assert win32process.GetWindowThreadProcessId(hwnd)[1] in (
                [child.pid] + [p.pid for p in psutil.Process(child.pid).children(recursive=True)])
            assert reader.available(hwnd)
            controls = reader.controls(hwnd)
            button = next(c for c in controls if c.name == "Save document")
            print("PASS: Windows UI Automation found the test button", flush=True)
            lines = reader.read(hwnd)
            assert any("save document" in line.name.lower() for line in lines), lines
            print("PASS: Windows OCR read the test window", flush=True)
            if win32gui.GetForegroundWindow() != hwnd:
                raise RuntimeError("Test window lost focus. Activation skipped.")
            reply = queue.Queue()
            threading.Thread(target=lambda: reply.put(child.stdout.readline().strip()), daemon=True).start()
            reader.activate(hwnd, button)
            assert reply.get(timeout=4) == "activated"
            print("PASS: revalidated and invoked the test button", flush=True)
        finally:
            if child.poll() is None:
                if 'hwnd' in locals() and win32gui.IsWindow(hwnd):
                    win32gui.PostMessage(hwnd, 0x10, 0, 0)
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.terminate()


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Requires Windows.")
    if "--sample" in sys.argv:
        sample_window()
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as worker:
            worker.submit(check).result()
