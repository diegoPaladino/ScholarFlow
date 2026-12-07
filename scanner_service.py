"""NAPS2 acquisition only. Importing this module never starts a scan."""
from dataclasses import dataclass, asdict
from pathlib import Path
import json
import os
import re
import subprocess
import threading
import time
import tempfile
import uuid
import xml.etree.ElementTree as ET


DEFAULT_CONSOLE = r"C:\Users\Public\SCANNER OPENSOURCE\App\NAPS2.Console.exe"
SOURCES = {"Simplex": "feeder", "Duplex": "duplex", "Mesa": "glass"}


class ScannerError(Exception):
    """Operator-safe failure; raw console output must never reach logs/UI."""


class ScanCancelled(ScannerError):
    pass


@dataclass(frozen=True)
class ScannerSettings:
    executable: str = DEFAULT_CONSOLE
    profile: str = "Kyocera ECOSYS M3655idn (192.168.1.12)"
    simplex_via_duplex: bool = False

    @classmethod
    def load(cls, path):
        path = Path(path)
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not all(isinstance(data.get(k), str) and data[k].strip()
                       for k in ("executable", "profile")):
                raise ValueError()
            if not isinstance(data.get('simplex_via_duplex', False), bool):
                raise ValueError()
            return cls(data["executable"], data["profile"], data.get('simplex_via_duplex', False))
        except (OSError, ValueError, TypeError):
            raise ScannerError("Configuração do scanner inválida. Abra Configurar scanner.") from None

    def save(self, path):
        if not self.executable.strip() or not self.profile.strip():
            raise ScannerError("Informe o executável e o nome exato do perfil.")
        path = Path(path)
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            temporary.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def profiles_path(executable):
    app = Path(executable).parent
    # Match the portable distribution, without copying NAPS2 or its profiles.
    if (app.parent / "NAPS2.Portable.exe").is_file():
        return app.parent / "Data" / "profiles.xml"
    return Path(os.environ.get("APPDATA", str(Path.home()))) / "NAPS2" / "profiles.xml"


def read_profiles(executable):
    try:
        root = ET.parse(profiles_path(executable)).getroot()
        return list(root)
    except (OSError, ET.ParseError):
        raise ScannerError("Perfis não encontrados. Configure um perfil eSCL no NAPS2 e tente novamente.") from None


def selected_profile(settings):
    matches = [p for p in read_profiles(settings.executable)
               if p.findtext("DisplayName") == settings.profile]
    if len(matches) != 1:
        raise ScannerError("Perfil ausente ou duplicado. Confira o nome exato em Configurar scanner.")
    profile = matches[0]
    if profile.findtext("DriverName", "").lower() != "escl":
        raise ScannerError("Selecione um perfil com driver eSCL no NAPS2.")
    return profile


def supported_sources(settings):
    caps = selected_profile(settings).findtext("Caps/PaperSources", "")
    advertised = {s.strip().lower() for s in caps.split(",")}
    return [label for label, value in SOURCES.items() if value in advertised]


def build_command(settings, source, output):
    if source not in SOURCES:
        raise ScannerError("Selecione Simplex, Duplex ou Mesa.")
    return [settings.executable, "-p", settings.profile, "-o", str(output),
            "--dpi", "300", "--source", ('duplex' if source == 'Simplex' and settings.simplex_via_duplex else SOURCES[source]), "--pagesize", "a4",
            "--bitdepth", "color", "--disableocr"]


def keep_fronts(path):
    """Explicit compatibility mode: duplex acquisition, fronts 1/3/5 in output."""
    import fitz
    temporary = path.with_suffix('.fronts.pdf')
    try:
        with fitz.open(path) as document:
            if document.page_count % 2:
                raise ScannerError('Duplex retornou número ímpar de páginas; não é seguro separar frentes. Use o modo Duplex e confira o PDF.')
            document.select(list(range(0, document.page_count, 2)))
            document.save(temporary)
        validate_pdf(temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def failure_message(source, code, diagnostic):
    text = diagnostic.lower()
    if any(k in text for k in ('no paper', 'nopaper', 'feederempty', 'feeder empty', 'sem papel', 'paperjam', 'paper jam', 'alimentador vazio')):
        reason = 'Verifique papel e obstruções no alimentador.'
    elif any(k in text for k in ('busy', 'unavailable', 'connect', 'offline', '503')):
        reason = 'Scanner ocupado ou indisponível. Confira conexão e aguarde a liberação.'
    else:
        reason = 'Confira conexão, papel, perfil e disponibilidade do scanner.'
    http = re.search(r'(?:status code|http)[^\d]{0,30}([45]\d{2})', text)
    if http:
        reason += ' Resposta HTTP do equipamento: ' + http.group(1) + '.'
    return f'NAPS2: falha em {source} (código {code}). {reason}'


def validate_pdf(path):
    import fitz  # Existing PyMuPDF dependency; no additional OCR dependency.
    try:
        path = Path(path)
        with path.open("rb") as stream:
            if not stream.read(8).startswith(b"%PDF-"):
                raise ValueError()
            stream.seek(max(0, path.stat().st_size - 4096))
            if b"%%EOF" not in stream.read():
                raise ValueError()
        with fitz.open(path) as document:
            if not document.is_pdf or document.needs_pass or document.is_repaired or document.page_count < 1:
                raise ValueError()
            for page in document:
                if page.rect.is_empty or page.rect.is_infinite:
                    raise ValueError()
                # Parse page contents too, without creating full-resolution images.
                page.get_displaylist()
    except Exception:
        raise ScannerError("O NAPS2 não produziu um PDF íntegro. Confira o papel e tente novamente.") from None


class ScannerService:
    def __init__(self, output_dir, timeout=900):
        self.output_dir = Path(output_dir)
        self.timeout = timeout
        self._lock = threading.Lock()

    @staticmethod
    def preflight(settings, source):
        if not Path(settings.executable).is_file():
            raise ScannerError("NAPS2.Console.exe não encontrado. Confira Configurar scanner.")
        if source not in supported_sources(settings):
            raise ScannerError("A fonte escolhida não está disponível no perfil. Atualize o perfil no NAPS2.")
        if source == 'Simplex' and settings.simplex_via_duplex:
            if 'Duplex' not in supported_sources(settings):
                raise ScannerError('Simplex compatível requer suporte duplex.')
            if selected_profile(settings).findtext('ExcludeBlankPages', 'false').lower() != 'false':
                raise ScannerError('Desative a exclusão de páginas em branco no perfil antes de usar Simplex compatível.')
        try:
            result = subprocess.run([settings.executable, "--help"], shell=False,
                                    stdin=subprocess.DEVNULL, capture_output=True,
                                    timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            raise ScannerError("Não foi possível verificar o NAPS2. Confira a instalação e tente novamente.") from None
        # NAPS2 8.6.1 writes successful --help output to stderr on Windows.
        help_text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
        required = ("--profile", "--output", "--dpi", "--source", "--pagesize", "--bitdepth", "--disableocr")
        if result.returncode or any(option not in help_text for option in required):
            raise ScannerError("A CLI selecionada não oferece os argumentos necessários ao ScholarFlow.")
        # Fail safely if a copied link-local profile references a nonexistent interface.
        uri = selected_profile(settings).findtext("Device/ConnectionUri", "")
        match = re.search(r"\[fe80:[^\]]*%(\d+)\]", uri, re.I)
        if match:
            import socket
            try:
                socket.if_indextoname(int(match.group(1)))
            except OSError:
                raise ScannerError("O perfil IPv6 usa uma interface antiga. Selecione novamente o equipamento no NAPS2.") from None

    @staticmethod
    def _stop(process):
        # Only the subprocess created for this request, never other NAPS2 instances.
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def scan(self, settings, source, cancel, progress=lambda message: None):
        if not self._lock.acquire(blocking=False):
            raise ScannerError("Já existe uma digitalização em andamento.")
        process = None
        job_dir = None
        success = False
        diagnostic = None
        try:
            if cancel.is_set():
                raise ScanCancelled("Digitalização cancelada.")
            progress("Verificando scanner e perfil…")
            self.preflight(settings, source)
            if cancel.is_set():
                raise ScanCancelled("Digitalização cancelada.")
            job_dir = self.output_dir / uuid.uuid4().hex
            job_dir.mkdir(parents=True, exist_ok=False)
            output = job_dir / ("scan_" + uuid.uuid4().hex + ".pdf")
            progress("Digitalizando… Aguarde o alimentador ou a mesa.")
            diagnostic = tempfile.TemporaryFile()
            process = subprocess.Popen(build_command(settings, source, output), shell=False,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=diagnostic,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            deadline = time.monotonic() + self.timeout
            while process.poll() is None:
                if cancel.wait(0.1):
                    raise ScanCancelled("Digitalização cancelada. Confira o alimentador antes de tentar novamente.")
                if time.monotonic() >= deadline:
                    raise ScannerError("Tempo limite de digitalização excedido. Confira a impressora e a rede.")
            if cancel.is_set():
                raise ScanCancelled("Digitalização cancelada.")
            if process.returncode:
                diagnostic.seek(0)
                detail = diagnostic.read(65536).decode('utf-8', errors='replace')
                raise ScannerError(failure_message(source, process.returncode, detail))
            progress("Validando PDF…")
            validate_pdf(output)
            if source == 'Simplex' and settings.simplex_via_duplex:
                progress('Conservando somente as frentes da captura duplex…')
                keep_fronts(output)
            if cancel.is_set():
                raise ScanCancelled("Digitalização cancelada.")
            success = True
            return output
        except OSError:
            raise ScannerError("Não foi possível executar o NAPS2 ou gravar o PDF. Confira permissões e espaço em disco.") from None
        finally:
            try:
                if process is not None:
                    self._stop(process)
                if diagnostic is not None:
                    diagnostic.close()
            finally:
                try:
                    if job_dir is not None and not success:
                        # Remove only this request's partial files, not other documents.
                        for path in job_dir.glob("*"):
                            if path.is_file():
                                path.unlink(missing_ok=True)
                        job_dir.rmdir()
                except OSError:
                    # A locked partial file must not mask the original error or lock the service.
                    pass
                finally:
                    self._lock.release()
