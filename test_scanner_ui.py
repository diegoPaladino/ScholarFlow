"""Headless Tk simulation: no NAPS2 calls, PDFs, or production state."""
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import scanner_ui


class Variable:
    def __init__(self, value='', **kwargs): self.value = value
    def get(self): return self.value
    def set(self, value): self.value = value


class Widget:
    instances = []
    main_thread = None

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs
        self.instances.append(self)

    def configure(self, **kwargs):
        assert threading.get_ident() == self.main_thread, 'Tk accessed from worker'
        self.kwargs.update(kwargs)

    def __setitem__(self, key, value): self.configure(**{key: value})
    def __getattr__(self, name): return lambda *args, **kwargs: None


class ScannerUITests(unittest.TestCase):
    def setUp(self):
        Widget.instances = []
        Widget.main_thread = threading.get_ident()
        for name in ['Toplevel', 'StringVar']:
            p = patch.object(scanner_ui.tk, name, Variable if name == 'StringVar' else Widget)
            p.start(); self.addCleanup(p.stop)
        for name in ['Label', 'Combobox', 'Progressbar', 'Frame', 'Button']:
            p = patch.object(scanner_ui.ttk, name, Widget)
            p.start(); self.addCleanup(p.stop)
        p = patch.object(scanner_ui, 'messagebox')
        self.messages = p.start(); self.addCleanup(p.stop)
        p = patch.object(scanner_ui, 'supported_sources', return_value=['Simplex', 'Duplex', 'Mesa'])
        p.start(); self.addCleanup(p.stop)
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Mock()
        self.callbacks = []
        self.root.after.side_effect = lambda delay, callback: self.callbacks.append(callback)
        self.context = ['synthetic-student']
        self.field = ['old-file']
        self.reservations = []
        self.ui = scanner_ui.ScannerUI(self.root, Path(self.temp.name), lambda: False,
                                        self.reservations.append, lambda: tuple(self.context))
        self.deliver = Mock()

    def open_and_start(self, scan):
        self.ui.service.scan = scan
        self.ui.open('histórico', self.deliver, lambda: tuple(self.field))
        button = next(w for w in Widget.instances if w.kwargs.get('text') == 'Digitalizar')
        button.kwargs['command']()

    def drain(self):
        deadline = time.monotonic() + 2
        while self.ui.active and time.monotonic() < deadline:
            if self.callbacks:
                self.callbacks.pop(0)()
            time.sleep(0.001)
        self.assertFalse(self.ui.active)

    def test_worker_delivers_only_when_main_thread_polls(self):
        worker_done = threading.Event()
        def scan(settings, source, cancel, progress):
            self.assertNotEqual(threading.get_ident(), Widget.main_thread)
            progress('Digitalizando…')
            worker_done.set()
            return Path('synthetic.pdf')
        self.open_and_start(scan)
        self.assertTrue(worker_done.wait(1))
        self.deliver.assert_not_called()
        self.drain()
        self.deliver.assert_called_once_with('synthetic.pdf')
        self.assertEqual(self.reservations, [True, False])

    def test_changed_student_or_manual_selection_does_not_overwrite(self):
        self.open_and_start(lambda *args: Path('synthetic.pdf'))
        self.context.append('changed')
        self.field.append('manual.pdf')
        self.drain()
        self.deliver.assert_not_called()
        self.messages.showinfo.assert_called_once()

    def test_error_releases_reservation_and_never_loads_pdf(self):
        def scan(*args): raise scanner_ui.ScannerError('Falha simulada')
        self.open_and_start(scan)
        self.drain()
        self.deliver.assert_not_called()
        self.assertEqual(self.reservations, [True, False])
        self.messages.showerror.assert_called_once()

    def test_cancel_button_signals_worker(self):
        entered = threading.Event()
        def scan(settings, source, cancel, progress):
            entered.set()
            cancel.wait(1)
            raise scanner_ui.ScanCancelled('Cancelado')
        self.open_and_start(scan)
        self.assertTrue(entered.wait(1))
        button = next(w for w in Widget.instances if w.kwargs.get('text') == 'Cancelar')
        button.kwargs['command']()
        self.assertTrue(self.ui.cancel.is_set())
        self.drain()
        self.deliver.assert_not_called()

    def test_busy_ui_never_starts_scanner(self):
        self.ui.busy = lambda: True
        self.ui.service.scan = Mock()
        self.ui.open('boletim', self.deliver, lambda: ())
        self.ui.service.scan.assert_not_called()
        self.messages.showinfo.assert_called_once()


if __name__ == '__main__':
    unittest.main()
