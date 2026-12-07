from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import fitz
import scanner_service as s


class ModeTests(unittest.TestCase):
    def test_native_and_compatible_sources_preserve_duplex_and_glass(self):
        for compatible in (False, True):
            settings = s.ScannerSettings(simplex_via_duplex=compatible)
            for mode, expected in [('Simplex', 'duplex' if compatible else 'feeder'), ('Duplex', 'duplex'), ('Mesa', 'glass')]:
                cmd = s.build_command(settings, mode, 'output.pdf')
                self.assertEqual(cmd[cmd.index('--source') + 1], expected)

    def test_fronts_only_and_pdf_remains_valid(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.pdf'
            with fitz.open() as doc:
                for label in ('front one', 'back one', 'front two', 'back two'):
                    doc.new_page().insert_text((20, 20), label)
                doc.save(path)
            s.keep_fronts(path)
            s.validate_pdf(path)
            with fitz.open(path) as doc:
                self.assertEqual([p.get_text().strip() for p in doc], ['front one', 'front two'])
            self.assertEqual(len(list(Path(folder).iterdir())), 1)

    def test_odd_duplex_is_not_silently_truncated(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.pdf'
            with fitz.open() as doc:
                doc.new_page()
                doc.save(path)
            original = path.read_bytes()
            with self.assertRaisesRegex(s.ScannerError, 'ímpar'):
                s.keep_fronts(path)
            self.assertEqual(path.read_bytes(), original)

    def test_safe_diagnostics_do_not_return_raw_document_content(self):
        for diagnostic, expected in [('NoPaperException PRIVATE', 'papel'), ('HTTP 503 PRIVATE', 'indisponível'),
                                     ('status code does not indicate success: 500 PRIVATE', '500')]:
            message = s.failure_message('Simplex', 1, diagnostic)
            self.assertIn(expected, message)
            self.assertIn('código 1', message)
            self.assertNotIn('PRIVATE', message)

    def test_blank_page_removal_blocks_compatible_mode(self):
        import xml.etree.ElementTree as ET
        profile = ET.fromstring('<ScanProfile><ExcludeBlankPages>true</ExcludeBlankPages></ScanProfile>')
        with patch('scanner_service.Path.is_file', return_value=True), patch('scanner_service.supported_sources', return_value=['Simplex', 'Duplex']), patch('scanner_service.selected_profile', return_value=profile), patch('scanner_service.subprocess.run') as run:
            with self.assertRaisesRegex(s.ScannerError, 'branco'):
                s.ScannerService.preflight(s.ScannerSettings(simplex_via_duplex=True), 'Simplex')
            run.assert_not_called()

    def test_successful_scan_all_native_modes(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(s.ScannerService, 'preflight'):
            service = s.ScannerService(Path(folder))
            def launch(cmd, **kw):
                with fitz.open() as doc:
                    doc.new_page()
                    doc.save(cmd[cmd.index('-o') + 1])
                return Mock(poll=Mock(return_value=0), returncode=0)
            with patch('scanner_service.subprocess.Popen', side_effect=launch):
                for mode in ('Simplex', 'Duplex', 'Mesa'):
                    s.validate_pdf(service.scan(s.ScannerSettings(), mode, threading.Event()))


if __name__ == '__main__':
    unittest.main()
