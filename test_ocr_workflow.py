import ast
from pathlib import Path
import os
import unittest
from unittest.mock import Mock
import test_pdf_ocr


class RegionSafetyTests(unittest.TestCase):
    setUp = test_pdf_ocr.PdfOcrTests.setUp

    def test_cancel_blocks_preparation_and_cache(self):
        for state in ('cancelado', 'pendente'):
            selections = {self.path: {state: True}}
            with self.assertRaisesRegex(ValueError, 'cancelada'):
                self.env['preparar_caminhos_para_ocr']([self.path], selections)
            with self.assertRaises(ValueError):
                self.env['calcular_chave_cache_ocr_arquivos']([self.path], selections, 'synthetic')

    def test_automatic_discovery_never_silently_reuses_old_crops(self):
        tree = ast.parse(Path('main.py').read_text(encoding='utf-8-sig'))
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                    and n.name == 'carregar_arquivos_historico_automaticamente')
        cancelled = object()
        env = dict(List=list, descobrir_arquivos_historico_automaticamente=lambda: ['new.pdf'],
                   atualizar_campo_arquivos=Mock(), status_scan_var=Mock(), AUTO_HISTORICO_DIR='synthetic',
                   root=Mock(), coletar_recortes_ocr=Mock(return_value=cancelled), OCR_SELECTOR_CANCELLED=cancelled,
                   recortes_historico_por_arquivo={'old.pdf': (1, 2, 3, 4)})
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<auto-regions>', 'exec'), env)
        self.assertEqual(env['carregar_arquivos_historico_automaticamente'](), ['new.pdf'])
        self.assertEqual(env['recortes_historico_por_arquivo'], {'new.pdf': {'pendente': True}})
        self.assertEqual(env['carregar_arquivos_historico_automaticamente'](True), [])
        self.assertEqual(env['recortes_historico_por_arquivo'], {'new.pdf': {'cancelado': True}})

    def test_only_authorized_pages_are_sent_and_original_intact(self):
        original = Path(self.path).read_bytes()
        selections = {self.path: {'paginas': [{'excluir': True}, (10, 20, 60, 80)]}}
        processed, temporary = self.env['preparar_caminhos_para_ocr']([self.path], selections)
        try:
            self.assertEqual(len(processed), 1)
            payload = self.env['construir_conteudo_usuario_arquivos_openai'](processed, 1000, '', '')
            self.assertEqual(sum(p['type'] == 'input_image' for p in payload), 1)
            self.assertEqual(Path(self.path).read_bytes(), original)
            key = self.env['calcular_chave_cache_ocr_arquivos']
            self.assertNotEqual(key([self.path], selections, 'm'), key([self.path], {}, 'm'))
        finally:
            for path in temporary:
                os.remove(path)

    def test_excluding_all_pages_or_stale_page_count_never_falls_back(self):
        for pages in ([{'excluir': True}] * 2, [None], []):
            with self.assertRaises(ValueError):
                self.env['preparar_caminhos_para_ocr']([self.path], {self.path: {'paginas': pages}})

    def test_previous_page_navigation_and_new_crop(self):
        selector = Mock(side_effect=[(1, 2, 30, 40), {'navegar': -1}, (2, 3, 40, 50), {'excluir': True}])
        self.env['selecionar_regiao_ocr_em_janela'] = selector
        result = self.env['coletar_recortes_ocr'](None, [self.path], 'synthetic')
        self.assertEqual([c.args[-1] for c in selector.call_args_list], [0, 1, 0, 1])
        self.assertEqual(result[self.path]['paginas'], [(2, 3, 40, 50), {'excluir': True}])

    def test_delivery_and_cancel_isolate_three_document_states(self):
        tree = ast.parse(Path('main.py').read_text(encoding='utf-8-sig'))
        nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in
                 {'carregar_pdf_digitalizado', 'editar_regioes_ocr'}]
        for kind in ('historico', 'boletim', 'documento'):
            cancelled = object()
            env = dict(ocr_estado={'ativo': False}, root=Mock(), OCR_SELECTOR_CANCELLED=cancelled,
                       coletar_recortes_ocr=Mock(return_value=cancelled), messagebox=Mock(),
                       obter_caminhos_scan=lambda: ['new.pdf'], obter_caminhos_documento=lambda: ['new.pdf'],
                       recortes_historico_por_arquivo={'old': 'history'}, recortes_documento_por_arquivo={'old': 'civil'},
                       estado_boletim={'arquivos': ['old'], 'resultado': {'old': True}, 'recortes': {'old': 'report'}},
                       atualizar_campo_arquivos=Mock(), atualizar_campo_documentos=Mock(),
                       arquivo_boletim_var=Mock(), status_scan_var=Mock(), status_boletim_var=Mock(), status_documento_var=Mock())
            exec(compile(ast.Module(body=nodes, type_ignores=[]), '<delivery>', 'exec'), env)
            env['carregar_pdf_digitalizado'](kind, 'new.pdf')
            target = env['estado_boletim']['recortes'] if kind == 'boletim' else env[
                'recortes_historico_por_arquivo' if kind == 'historico' else 'recortes_documento_por_arquivo']
            self.assertEqual(target, {'new.pdf': {'cancelado': True}})
            self.assertFalse(env['ocr_estado']['ativo'])
            env['coletar_recortes_ocr'].assert_called_once()
            if kind != 'boletim': self.assertEqual(env['estado_boletim']['arquivos'], ['old'])
            if kind != 'historico': self.assertEqual(env['recortes_historico_por_arquivo'], {'old': 'history'})
            if kind != 'documento': self.assertEqual(env['recortes_documento_por_arquivo'], {'old': 'civil'})

    def test_visual_coordinates_after_zoom_match_original_pixels(self):
        import tkinter as tk
        from tkinter import ttk
        from PIL import Image, ImageTk
        tree = ast.parse(Path('main.py').read_text(encoding='utf-8-sig'))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'selecionar_regiao_ocr_em_janela')
        env = dict(self.env, tk=tk, ttk=ttk, ImageTk=ImageTk, messagebox=Mock(),
                   maximizar_janela_tk=lambda w: None)
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<coordinates>', 'exec'), env)
        root = tk.Tk()
        try:
            def interact(window):
                window.update()
                children = [c for frame in window.winfo_children() for c in frame.winfo_children()]
                buttons = {c.cget('text'): c for c in children if isinstance(c, ttk.Button)}
                canvas = next(c for c in children if isinstance(c, tk.Canvas))
                buttons['Confirmar recorte'].invoke()
                self.assertTrue(window.winfo_exists())  # No implicit full-page confirmation.
                buttons['Zoom +'].invoke()
                window.update()
                # Place events relative to the displayed image, accounting for Tk's viewport border.
                x0, y0 = round(-canvas.canvasx(0)), round(-canvas.canvasy(0))
                canvas.event_generate('<ButtonPress-1>', x=x0 + 10, y=y0 + 20)
                canvas.event_generate('<B1-Motion>', x=x0 + 70, y=y0 + 90)
                canvas.event_generate('<ButtonRelease-1>', x=x0 + 70, y=y0 + 90)
                buttons['Confirmar recorte'].invoke()
            root.wait_window = interact
            path = str(Path(self.folder.name) / 'coordinates.png')
            Image.new('RGB', (80, 120), 'white').save(path)
            self.assertEqual(env['selecionar_regiao_ocr_em_janela'](root, path, 'synthetic'), (8, 16, 56, 72))
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
