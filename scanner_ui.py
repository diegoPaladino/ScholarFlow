"""Tk controls and main-thread delivery for document acquisition."""
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from scanner_service import (ScannerSettings, ScannerService, ScannerError,
                             ScanCancelled, read_profiles, supported_sources)


class ScannerUI:
    def __init__(self, root, project_dir, busy, reserve, context):
        self.root = root
        self.settings_path = Path(project_dir) / "scanner_settings.json"
        self.service = ScannerService(Path(project_dir) / "cache_digitalizacoes")
        self.busy = busy
        self.reserve = reserve
        self.context = context
        self.active = False
        self.cancel = threading.Event()
        self.root.bind("<Destroy>", self._destroyed, add="+")

    def _destroyed(self, event):
        if event.widget is self.root:
            self.cancel.set()

    def configure(self, parent):
        try:
            settings = ScannerSettings.load(self.settings_path)
        except ScannerError:
            settings = ScannerSettings()
        window = tk.Toplevel(parent)
        window.title("Configurar scanner")
        window.transient(parent)
        executable = tk.StringVar(value=settings.executable)
        profile = tk.StringVar(value=settings.profile)
        compatible = tk.BooleanVar(value=settings.simplex_via_duplex)
        ttk.Label(window, text="NAPS2.Console.exe:").grid(row=0, column=0, padx=8, pady=8)
        ttk.Entry(window, textvariable=executable, width=66).grid(row=0, column=1, padx=8)
        names = ttk.Combobox(window, textvariable=profile, width=63)
        ttk.Label(window, text="Perfil eSCL:").grid(row=1, column=0, padx=8, pady=8)
        names.grid(row=1, column=1, padx=8)

        def refresh():
            try:
                names["values"] = [p.findtext("DisplayName", "") for p in read_profiles(executable.get())
                                   if p.findtext("DriverName", "").lower() == "escl"]
            except ScannerError:
                names["values"] = ()

        def browse():
            selected = filedialog.askopenfilename(parent=window, title="Selecione NAPS2.Console.exe",
                                                  filetypes=[("Executável", "*.exe")])
            if selected:
                executable.set(selected)
                refresh()

        def save():
            try:
                selected = ScannerSettings(executable.get().strip(), profile.get().strip(), compatible.get())
                if not Path(selected.executable).is_file():
                    raise ScannerError("Executável não encontrado.")
                if not supported_sources(selected):
                    raise ScannerError("O perfil não informa fontes disponíveis. Atualize-o no NAPS2.")
                selected.save(self.settings_path)
            except (ScannerError, OSError) as exc:
                text = str(exc) if isinstance(exc, ScannerError) else "Não foi possível salvar a configuração local."
                messagebox.showerror("Scanner", text, parent=window)
                return
            window.destroy()

        ttk.Button(window, text="Procurar…", command=browse).grid(row=0, column=2, padx=8)
        ttk.Button(window, text="Atualizar perfis", command=refresh).grid(row=1, column=2, padx=8)
        ttk.Label(window, text="300 DPI · A4 · colorido · PDF · OCR do NAPS2 desativado").grid(
            row=2, column=0, columnspan=3, padx=8, pady=8)
        ttk.Checkbutton(window, text='Simplex compatível: capturar duplex e conservar somente as frentes (1, 3, 5…).',
                        variable=compatible).grid(row=3, column=0, columnspan=3, padx=8, pady=8)
        ttk.Label(window, text='Use após conferir a ordem frente/verso. Não exclua páginas em branco no perfil NAPS2.').grid(
            row=4, column=0, columnspan=3, padx=8)
        ttk.Button(window, text="Salvar", command=save).grid(row=5, column=1, pady=10)
        refresh()
        window.grab_set()
        parent.wait_window(window)

    def open(self, title, deliver, fingerprint):
        if self.active or self.busy():
            messagebox.showinfo("Scanner", "Aguarde a operação atual antes de digitalizar.", parent=self.root)
            return
        window = tk.Toplevel(self.root)
        window.title("Digitalizar — " + title)
        window.transient(self.root)
        source = tk.StringVar(value="Duplex")
        status = tk.StringVar(value="Selecione a fonte e clique em Digitalizar.")
        ttk.Label(window, text="Fonte do scanner:").pack(padx=16, pady=(12, 4))
        choice = ttk.Combobox(window, textvariable=source, state="readonly", width=30)
        choice.pack(padx=16, pady=4)
        ttk.Label(window, textvariable=status, wraplength=440).pack(padx=16, pady=8)
        bar = ttk.Progressbar(window, mode="indeterminate", length=360)
        bar.pack(padx=16, pady=4)
        buttons = ttk.Frame(window)
        buttons.pack(padx=16, pady=12)
        running = {"value": False}
        settings = {"value": None}

        def refresh():
            try:
                current = ScannerSettings.load(self.settings_path)
                sources = supported_sources(current)
                settings["value"] = current
                choice["values"] = sources
                if source.get() not in sources:
                    source.set(sources[0] if sources else "")
                start_button.configure(state="normal" if sources else "disabled")
            except ScannerError as exc:
                settings["value"] = None
                status.set(str(exc))
                start_button.configure(state="disabled")

        def configure():
            self.configure(window)
            refresh()

        def close():
            if running["value"]:
                self.cancel.set()
                status.set("Cancelando… Aguarde a liberação do scanner.")
                cancel_button.configure(state="disabled")
            else:
                window.destroy()

        def start():
            if self.active or self.busy() or settings["value"] is None:
                return
            self.active = running["value"] = True
            self.reserve(True)
            self.cancel = threading.Event()
            events = queue.Queue()
            original_context = (self.context(), fingerprint())
            current_settings, current_source = settings["value"], source.get()
            start_button.configure(state="disabled")
            config_button.configure(state="disabled")
            choice.configure(state="disabled")
            cancel_button.configure(text="Cancelar")
            bar.start(12)

            def worker():
                try:
                    result = self.service.scan(current_settings, current_source, self.cancel,
                                               lambda text: events.put(("progress", text)))
                    events.put(("done", result))
                except ScanCancelled as exc:
                    events.put(("cancelled", str(exc)))
                except ScannerError as exc:
                    events.put(("error", str(exc)))
                except Exception:
                    events.put(("error", "Falha inesperada na digitalização. Confira perfil, rede e espaço em disco."))

            def poll():
                try:
                    while True:
                        kind, value = events.get_nowait()
                        if kind == "progress":
                            if not self.cancel.is_set():
                                status.set(value)
                            continue
                        self.active = running["value"] = False
                        self.reserve(False)
                        bar.stop()
                        config_button.configure(state="normal")
                        choice.configure(state="readonly")
                        cancel_button.configure(text="Fechar", state="normal")
                        if kind == "done":
                            if self.cancel.is_set() or original_context != (self.context(), fingerprint()):
                                status.set("PDF preservado; o formulário mudou ou houve cancelamento após salvar.")
                                messagebox.showinfo("Scanner", "PDF salvo sem substituir o campo atual:\n" + str(value), parent=window)
                            else:
                                deliver(str(value))
                                status.set("PDF íntegro carregado no campo de " + title + ".")
                        else:
                            status.set(value)
                            if kind == "error":
                                messagebox.showerror("Scanner", value, parent=window)
                        refresh()
                        return
                except queue.Empty:
                    self.root.after(100, poll)

            # Allow cancellation cleanup to finish even if the main window closes.
            threading.Thread(target=worker, daemon=False).start()
            self.root.after(100, poll)

        start_button = ttk.Button(buttons, text="Digitalizar", command=start)
        start_button.pack(side="left", padx=4)
        config_button = ttk.Button(buttons, text="Configurar scanner…", command=configure)
        config_button.pack(side="left", padx=4)
        cancel_button = ttk.Button(buttons, text="Fechar", command=close)
        cancel_button.pack(side="left", padx=4)
        window.protocol("WM_DELETE_WINDOW", close)
        refresh()
