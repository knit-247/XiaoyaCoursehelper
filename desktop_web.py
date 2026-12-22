"""Native Windows WebView2 shell hosting the modern desktop web frontend."""
from __future__ import annotations

from pathlib import Path
import threading

from desktop_controller import DesktopController
from desktop_server import LocalDesktopServer
from licensing import asset_path
from models import VERSION


def _enable_dpi_awareness() -> None:
    try:
        import ctypes
        shcore = ctypes.windll.shcore
        try:
            shcore.SetProcessDpiAwareness(2)  # Per-Monitor DPI Aware
        except OSError:
            shcore.SetProcessDpiAwareness(1)  # System DPI Aware
    except (AttributeError, OSError):
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def run_webview_app(instance: int = 1, *, data_dir: Path | None = None, debug: bool = False) -> None:
    import webview

    _enable_dpi_awareness()
    window_holder: dict = {'window': None}

    def pick_folder(initial_dir: str) -> str:
        window = window_holder.get('window')
        if window is None:
            return ''
        dialog_type = getattr(getattr(webview, 'FileDialog', None), 'FOLDER', getattr(webview, 'FOLDER_DIALOG', None))
        result = window.create_file_dialog(dialog_type, directory=initial_dir or '')
        if isinstance(result, (list, tuple)) and result:
            return str(result[0])
        return str(result) if isinstance(result, str) else ''

    controller = DesktopController(instance=instance, data_dir=data_dir, folder_picker=pick_folder)
    server = LocalDesktopServer(controller)
    url = server.start()

    window = webview.create_window(
        f'XyaFlow 学习工作台 v{VERSION} · 单账号模式',
        url=url,
        width=1260,
        height=830,
        min_size=(960, 640),
        background_color='#FAFAFB',
        text_select=True,
    )
    window_holder['window'] = window

    closing_started = threading.Event()

    def on_closing():
        if closing_started.is_set():
            return True
        closing_started.set()

        def finish_close():
            try:
                controller.shutdown()
            finally:
                server.stop()
                try:
                    window.destroy()
                except Exception:
                    pass

        threading.Thread(target=finish_close, daemon=True, name='XiaoyaShutdown').start()
        return False

    window.events.closing += on_closing

    icon_file = asset_path('app.ico')
    try:
        webview.start(
            gui='edgechromium',
            debug=debug,
            private_mode=True,
            icon=str(icon_file) if icon_file.is_file() else None,
        )
    finally:
        controller.shutdown()
        server.stop()
