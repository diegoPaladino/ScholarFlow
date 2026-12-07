import ast
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import fitz
import scanner_service as scanner


PROFILE = '''<ArrayOfScanProfile><ScanProfile><DisplayName>Test profile</DisplayName>
<DriverName>escl</DriverName><Device><ConnectionUri>https://192.0.2.1:9096/eSCL</ConnectionUri></Device>
<Caps><PaperSources>Glass,Feeder,Duplex</PaperSources></Caps></ScanProfile></ArrayOfScanProfile>'''


def pdf(path):
    with fitz.open() as document:
        document.new_page().insert_text((20, 20), "Synthetic scanner test")
        document.save(path)


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.exe = self.root / 'App' / 'NAPS2.Console.exe'
        self.exe.parent.mkdir()
        self.exe.touch()
        (self.root / 'NAPS2.Portable.exe').touch()
        (self.root / 'Data').mkdir()
        (self.root / 'Data' / 'profiles.xml').write_text(PROFILE, encoding='utf-8')
        self.settings = scanner.ScannerSettings(str(self.exe), 'Test profile')
        self.service = scanner.ScannerService(self.root / 'output')
        self.cancel = threading.Event()

    def fake_process(self, args, **kwargs):
        self.arguments = args
        self.options = kwargs
        pdf(Path(args[args.index('-o') + 1]))
        return Mock(poll=Mock(return_value=0), returncode=0)

    def test_command_sources_and_no_overwrite_or_discovery(self):
        for label, cli in scanner.SOURCES.items():
            command = scanner.build_command(self.settings, label, self.root / 'name with spaces.pdf')
            self.assertEqual(command[command.index('--source') + 1], cli)
            for option in ['--disableocr', '-p', '--dpi', '--pagesize', '--bitdepth']:
                self.assertIn(option, command)
            self.assertEqual(command[command.index('--dpi') + 1], '300')
            self.assertEqual(command[command.index('--pagesize') + 1], 'a4')
            self.assertEqual(command[command.index('--bitdepth') + 1], 'color')
            self.assertNotIn('-f', command)
            self.assertNotIn('--listdevices', command)

    def test_settings_roundtrip_and_invalid_settings(self):
        path = self.root / 'settings.json'
        self.settings.save(path)
        self.assertEqual(scanner.ScannerSettings.load(path), self.settings)
        self.assertEqual(list(self.root.glob('*.tmp')), [])
        path.write_text('{broken', encoding='utf-8')
        with self.assertRaises(scanner.ScannerError):
            scanner.ScannerSettings.load(path)

    def test_sources_missing_profile_and_wrong_driver(self):
        self.assertEqual(scanner.supported_sources(self.settings), ['Simplex', 'Duplex', 'Mesa'])
        with self.assertRaises(scanner.ScannerError):
            scanner.supported_sources(scanner.ScannerSettings(str(self.exe), 'missing'))
        path = self.root / 'Data' / 'profiles.xml'
        path.write_text(PROFILE.replace('escl', 'wia'), encoding='utf-8')
        with self.assertRaises(scanner.ScannerError):
            scanner.supported_sources(self.settings)

    @patch('scanner_service.subprocess.run')
    def test_preflight_help_is_read_only(self, run):
        options = '--profile --output --dpi --source --pagesize --bitdepth --disableocr'
        run.return_value = Mock(returncode=0, stdout=b'', stderr=options.encode())
        self.service.preflight(self.settings, 'Duplex')
        self.assertEqual(run.call_args.args[0], [str(self.exe), '--help'])
        self.assertIs(run.call_args.kwargs['shell'], False)
        run.return_value.stderr = b'unsupported'
        with self.assertRaises(scanner.ScannerError):
            self.service.preflight(self.settings, 'Duplex')
        run.side_effect = subprocess.TimeoutExpired('help', 15)
        with self.assertRaises(scanner.ScannerError):
            self.service.preflight(self.settings, 'Duplex')

    @patch('scanner_service.subprocess.Popen')
    def test_missing_executable_never_launches(self, popen):
        self.exe.unlink()
        with self.assertRaises(scanner.ScannerError):
            self.service.scan(self.settings, 'Duplex', self.cancel)
        popen.assert_not_called()

    @patch.object(scanner.ScannerService, 'preflight')
    def test_success_and_unique_pdf_paths(self, preflight):
        with patch('scanner_service.subprocess.Popen', side_effect=self.fake_process):
            first = self.service.scan(self.settings, 'Duplex', self.cancel)
            original = first.read_bytes()
            second = self.service.scan(self.settings, 'Mesa', self.cancel)
        self.assertNotEqual(first.name, second.name)
        self.assertEqual(first.read_bytes(), original)
        scanner.validate_pdf(second)
        self.assertIs(self.options['shell'], False)
        self.assertTrue(self.options['stderr'].closed)  # Diagnostics are transient and never published.

    @patch.object(scanner.ScannerService, 'preflight')
    def test_nonzero_exit_does_not_expose_output(self, preflight):
        process = Mock(poll=Mock(return_value=7), returncode=7)
        with patch('scanner_service.subprocess.Popen', return_value=process):
            with self.assertRaises(scanner.ScannerError) as error:
                self.service.scan(self.settings, 'Duplex', self.cancel)
        self.assertNotIn('stderr', str(error.exception))
        self.assertEqual(list((self.root / 'output').iterdir()), [])

    @patch.object(scanner.ScannerService, 'preflight')
    def test_cancel_terminates_only_owned_process_and_removes_partial(self, preflight):
        process = Mock(poll=Mock(return_value=None))
        process.terminate.side_effect = lambda: process.poll.configure_mock(return_value=-1)
        def launch(args, **kwargs):
            Path(args[args.index('-o')+1]).write_bytes(b'%PDF-partial')
            self.cancel.set()
            return process
        with patch('scanner_service.subprocess.Popen', side_effect=launch) as popen:
            with self.assertRaises(scanner.ScanCancelled):
                self.service.scan(self.settings, 'Duplex', self.cancel)
        self.assertEqual(popen.call_count, 1)
        process.terminate.assert_called_once()
        self.assertEqual(list((self.root / 'output').iterdir()), [])

    @patch('scanner_service.subprocess.Popen')
    def test_cancel_before_launch(self, popen):
        self.cancel.set()
        with self.assertRaises(scanner.ScanCancelled):
            self.service.scan(self.settings, 'Duplex', self.cancel)
        popen.assert_not_called()

    @patch.object(scanner.ScannerService, 'preflight')
    def test_timeout_and_service_can_be_used_again(self, preflight):
        self.service.timeout = 0
        process = Mock(poll=Mock(return_value=None))
        process.terminate.side_effect = lambda: process.poll.configure_mock(return_value=-1)
        with patch('scanner_service.subprocess.Popen', return_value=process):
            with self.assertRaisesRegex(scanner.ScannerError, 'Tempo limite'):
                self.service.scan(self.settings, 'Duplex', self.cancel)
        process.terminate.assert_called_once()
        self.assertTrue(self.service._lock.acquire(False))
        self.service._lock.release()

    def test_pdf_integrity(self):
        path = self.root / 'test.pdf'
        for content in [b'', b'not pdf', b'%PDF-1.7\ntruncated']:
            path.write_bytes(content)
            with self.assertRaises(scanner.ScannerError):
                scanner.validate_pdf(path)
        pdf(path)
        scanner.validate_pdf(path)
        path.unlink()
        with fitz.open() as doc:
            doc.new_page()
            doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw='synthetic', user_pw='synthetic')
        with self.assertRaises(scanner.ScannerError):
            scanner.validate_pdf(path)

    @patch.object(scanner.ScannerService, 'preflight')
    def test_pdf_missing_after_success_rejected(self, preflight):
        with patch('scanner_service.subprocess.Popen', return_value=Mock(poll=Mock(return_value=0), returncode=0)):
            with self.assertRaises(scanner.ScannerError):
                self.service.scan(self.settings, 'Duplex', self.cancel)

    def test_concurrent_scan_rejected(self):
        self.service._lock.acquire()
        try:
            with self.assertRaisesRegex(scanner.ScannerError, 'andamento'):
                self.service.scan(self.settings, 'Duplex', self.cancel)
        finally:
            self.service._lock.release()

    @patch.object(scanner.ScannerService, 'preflight')
    def test_launch_error_is_sanitized_and_releases_lock(self, preflight):
        with patch('scanner_service.subprocess.Popen', side_effect=OSError('private path')):
            with self.assertRaises(scanner.ScannerError) as error:
                self.service.scan(self.settings, 'Simplex', self.cancel)
        self.assertNotIn('private path', str(error.exception))
        self.assertEqual(list((self.root / 'output').iterdir()), [])
        self.assertTrue(self.service._lock.acquire(False))
        self.service._lock.release()

    def test_stop_escalates_only_for_owned_process(self):
        process = Mock(poll=Mock(return_value=None))
        process.wait.side_effect = [subprocess.TimeoutExpired('owned', 5), 0]
        self.service._stop(process)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()
        finished = Mock(poll=Mock(return_value=0))
        self.service._stop(finished)
        finished.terminate.assert_not_called()

    @patch('scanner_service.subprocess.run')
    def test_stale_ipv6_scope_rejected_without_scan(self, run):
        run.return_value = Mock(returncode=0, stdout=b'', stderr=b'--profile --output --dpi --source --pagesize --bitdepth --disableocr')
        path = self.root / 'Data' / 'profiles.xml'
        path.write_text(PROFILE.replace('https://192.0.2.1:9096/eSCL', 'https://[fe80::1%999]:9096/eSCL'))
        with patch('socket.if_indextoname', side_effect=OSError()):
            with self.assertRaisesRegex(scanner.ScannerError, 'interface antiga'):
                self.service.preflight(self.settings, 'Duplex')

    def test_main_loading_resets_only_corresponding_document(self):
        tree = ast.parse(Path('main.py').read_text(encoding='utf-8-sig'))
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                    and n.name == 'carregar_pdf_digitalizado')
        for kind in ['historico', 'boletim', 'documento']:
            env = dict(recortes_historico_por_arquivo={'old': 1}, recortes_documento_por_arquivo={'old': 2},
                       estado_boletim={'resultado': {'old': 1}, 'arquivos': ['old'], 'recortes': {'old': 1}},
                       atualizar_campo_arquivos=Mock(), atualizar_campo_documentos=Mock(),
                       status_scan_var=Mock(), arquivo_boletim_var=Mock(), status_boletim_var=Mock(),
                       status_documento_var=Mock(), editar_regioes_ocr=Mock())
            exec(compile(ast.Module(body=[node], type_ignores=[]), '<scanner-delivery>', 'exec'), env)
            env['carregar_pdf_digitalizado'](kind, 'synthetic.pdf')
            env['editar_regioes_ocr'].assert_called_once_with(kind)
            if kind == 'historico':
                env['atualizar_campo_arquivos'].assert_called_once_with(['synthetic.pdf'])
                self.assertEqual(env['recortes_historico_por_arquivo'], {})
                self.assertEqual(env['estado_boletim']['arquivos'], ['old'])
            elif kind == 'documento':
                env['atualizar_campo_documentos'].assert_called_once_with(['synthetic.pdf'])
                self.assertEqual(env['recortes_documento_por_arquivo'], {})
                env['atualizar_campo_arquivos'].assert_not_called()
            else:
                self.assertEqual(env['estado_boletim'], dict(arquivos=['synthetic.pdf'], recortes={}, resultado=None))
                env['arquivo_boletim_var'].set.assert_called_once_with('synthetic.pdf')


if __name__ == '__main__':
    unittest.main()
