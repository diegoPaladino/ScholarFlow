"""Synthetic JSON → review → cache → submission integrity checks, without AI."""
import ast
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import boletim_bimestral as b
import boletim_media
from boletim_revisao import RevisaoBoletim, importar_json, indicadores, exigir_integridade
import test_boletim_bimestral as browser_fixture


def documento(notas):
    return dict(numero_matricula='202600001', nome_aluno='ALUNA TESTE', ano=str(datetime.now().year), turma='1 ANO A', notas=notas)


def nota(periodo='2º BIMESTRE', valor='9,5', disciplina='ARTES', **extra):
    return dict(disciplina=disciplina, bimestre=periodo, nota=valor, **extra)


class ImportTests(unittest.TestCase):
    def test_observed_json_goes_into_second_cell_with_first_empty(self):
        source = documento([nota()])
        original = deepcopy(source)
        result = b.conferir_periodos_extraidos(source)
        result = b.validar(result, '202600001')
        self.assertEqual(b.linhas_conferencia(result['notas']), [['ARTES', '', '9.5', '', '']])
        self.assertEqual(result['extracao_original'], original)
        self.assertEqual(source, original)
        self.assertEqual(indicadores(result), dict(extraidos=1, carregados=1, rejeitados=0, impeditivas=0))

    def test_all_unambiguous_period_identifiers_and_decimal_formats(self):
        for period, word in enumerate(('PRIMEIRO', 'SEGUNDO', 'TERCEIRO', 'QUARTO'), 1):
            for value in (period, str(period), f'{period}º', f'{period}º BIMESTRE', f'{period}° BIMESTRE', f'{word} BIMESTRE'):
                for grade, expected in [('9,5', '9.5'), ('9.5', '9.5'), ('9', '9'), (0, '0')]:
                    with self.subTest(value=value, grade=grade):
                        result = importar_json(documento([nota(value, grade)]))
                        self.assertEqual(result['notas'], [nota(str(period), expected)])
                        self.assertFalse(result['pendencias_periodos'])
                        self.assertEqual(b.validar(documento([nota(value, grade)]), '202600001')['notas'], result['notas'])

    def test_new_header_evidence_normalizes_both_sides_and_rejects_mismatch(self):
        result = importar_json(documento([nota('SEGUNDO BIMESTRE', '9,5', cabecalho_bimestre='2º BIMESTRE')]))
        self.assertEqual(result['notas'][0]['bimestre'], '2')
        for period, header in [('1', '2º'), ('2', ''), ('2', 'RECUPERAÇÃO 2º'), ('2', '1º e 2º')]:
            result = importar_json(documento([nota(period, cabecalho_bimestre=header)]))
            self.assertTrue(result['pendencias_periodos'])
            self.assertFalse(result['notas'])

    def test_ambiguity_unknown_subject_and_invalid_grade_have_explicit_reasons(self):
        for item in (nota('1 ou 2'), nota('2/3'), nota('5'), nota('2º RECUPERAÇÃO'),
                     nota(disciplina='DESCONHECIDA'), nota(valor='A'), nota(valor='11'), nota(valor='NaN'), 42):
            result = importar_json(documento([item]))
            self.assertEqual(indicadores(result)['impeditivas'], 1)
            self.assertTrue(result['registros_importacao'][0]['motivo'])
            self.assertEqual(result['registros_importacao'][0]['original'], item)
            with self.assertRaises(ValueError):
                exigir_integridade(dict(result, revisao_concluida=True))

    def test_equivalent_duplicates_are_visible_and_conflicts_block(self):
        result = importar_json(documento([nota(), nota('2', '9.50')]))
        self.assertEqual(len(result['notas']), 1)
        self.assertEqual(len(result['registros_importacao']), 2)
        self.assertEqual(result['registros_importacao'][1]['status'], 'duplicado')
        review = RevisaoBoletim(documento([nota(), nota('2', '8')]))
        self.assertEqual(indicadores(review.resultado)['impeditivas'], 2)
        with self.assertRaises(ValueError): review.para_lancamento(review.linhas(), True)
        review.corrigir('ARTES', '2', '8,5')
        self.assertFalse(review.resultado['pendencias_periodos'])
        self.assertEqual(review.para_lancamento(review.linhas(), True)['notas'][0]['nota'], '8.5')

    def test_legacy_pending_cache_recovers_without_api_and_preserves_existing_correction(self):
        raw = documento([nota(), nota('3', '8')])
        legacy = dict(raw, notas=[nota('3', '7.5')], extracao_original=deepcopy(raw), pendencias_periodos=[nota()])
        review = RevisaoBoletim(legacy)
        self.assertEqual(review.linhas(), [['ARTES', '', '9.5', '7.5', '']])
        review.reprocessar(review.linhas())
        self.assertEqual(review.linhas(), [['ARTES', '', '9.5', '7.5', '']])
        self.assertEqual(review.resultado['extracao_original'], raw)

    def test_existing_json_recovers_even_when_view_starts_with_no_rows(self):
        review = RevisaoBoletim(documento([nota()]))
        review.reprocessar([])
        self.assertEqual(review.linhas(), [['ARTES', '', '9.5', '', '']])

    def test_manual_zero_and_deletion_survive_reprocess_save_and_reopen(self):
        review = RevisaoBoletim(documento([nota(), nota('3', '8')]))
        review.corrigir('ARTES', '2', 0)
        review.corrigir('ARTES', '3', '')
        review.reprocessar(review.linhas())
        self.assertEqual(review.linhas(), [['ARTES', '', '0', '', '']])
        with tempfile.TemporaryDirectory() as folder:
            saved = b.salvar(folder, '202600001', review.para_salvar(review.linhas()), [])
            reopened = RevisaoBoletim(b.carregar(folder, '202600001')['boletins'][saved['ano']])
            self.assertEqual(reopened.linhas(), review.linhas())
            self.assertFalse(reopened.resultado['revisao_concluida'])

    def test_checkbox_cannot_bypass_no_notes_unresolved_or_table_payload_mismatch(self):
        for data in (documento([]), documento([nota(valor='A')]), documento([nota('1 ou 2')])):
            review = RevisaoBoletim(data)
            with self.assertRaises(ValueError): review.para_lancamento(review.linhas(), True)
            # Even clearing the old UI's pending array does not bypass source reconstruction.
            with self.assertRaises(ValueError):
                b.lancar(Mock(), '', dict(review.resultado, pendencias_periodos=[], revisao_concluida=True), 'A')
        review = RevisaoBoletim(documento([nota()]))
        with self.assertRaisesRegex(ValueError, 'obrigatória'): review.para_lancamento(review.linhas())
        with self.assertRaisesRegex(ValueError, 'diverge'): review.para_lancamento([['ARTES', '9.5', '', '', '']], True)
        changed = review.para_lancamento(review.linhas(), True)
        changed['notas'][0]['bimestre'] = '1'
        with self.assertRaisesRegex(ValueError, 'Divergência'): b.lancar(Mock(), '', changed, 'A')

    def test_explicit_record_resolution_and_discard_keep_audit_and_reimport(self):
        review = RevisaoBoletim(documento([nota('ambíguo'), nota(disciplina='DESCONHECIDA')]))
        review.resolver('1', nota=nota('2', '9.5'))
        with self.assertRaises(ValueError): review.resolver('2', descarte='')
        review.resolver('2', descarte='Disciplina não ofertada, conferida no original.')
        review.reprocessar()
        result = review.para_lancamento(review.linhas(), True)
        self.assertEqual(result['notas'], [nota('2', '9.5')])
        self.assertEqual(len(result['extracao_original']['notas']), 2)
        self.assertEqual(indicadores(result)['rejeitados'], 1)
        self.assertFalse(result['pendencias_periodos'])

    def test_partial_cards_mean_eligibility_and_original_failures_not_masked(self):
        review = RevisaoBoletim(documento([nota('2', '7'), nota('3', '8')]))
        result = review.para_lancamento(review.linhas(), True)
        suggestions, _ = boletim_media.sugerir(result, [1], 3, conferidas=True)
        self.assertEqual(suggestions[0]['nota'], '7.50')
        blocked = RevisaoBoletim(documento([nota('2', '7'), nota('3', '8'), nota('ambíguo', '9')]))
        with self.assertRaises(ValueError): boletim_media.sugerir(blocked.resultado, [1], 3, conferidas=True)


class ReviewWindowTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.env = dict(tk=tk, ttk=ttk, os=os, re=b.re, json=json, datetime=datetime,
            boletim_bimestral=b, root=self.root, __file__=str(Path(self.folder.name) / 'main.py'),
            estado_boletim=dict(resultado=documento([nota()]), arquivos=['synthetic.pdf']),
            numero_matricula_var=tk.StringVar(value='202600001'), ano_var=tk.StringVar(value=str(datetime.now().year)),
            arquivo_boletim_var=tk.StringVar(value='synthetic.pdf'), status_boletim_var=tk.StringVar(),
            carregar_base_rel_aluno=lambda: [dict(matricula='202600001', turma='1 ANO A')],
            messagebox=Mock(), lancamento_em_andamento={'ativo': False}, ocr_estado={'ativo': False},
            garantir_sessao_gemul=Mock(side_effect=AssertionError('Real GEMUL access forbidden')))
        tree = ast.parse(Path('main.py').read_text(encoding='utf-8-sig'))
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'revisar_boletim')
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<review-window>', 'exec'), self.env)

    def open(self):
        self.env['revisar_boletim']()
        self.root.update()
        window = next(w for w in self.root.winfo_children() if isinstance(w, self.tk.Toplevel))
        def children(w):
            return [w] + [c for child in w.winfo_children() for c in children(child)]
        widgets = children(window)
        table = next(w for w in widgets if isinstance(w, self.ttk.Treeview) and 'b1' in w['columns'])
        buttons = {w.cget('text'): w for w in widgets if isinstance(w, self.ttk.Button)}
        check = next(w for w in widgets if isinstance(w, self.ttk.Checkbutton))
        return widgets, table, buttons, check

    def test_window_recovers_correct_cell_preserves_manual_edit_and_saves_same_notes(self):
        widgets, table, buttons, check = self.open()
        self.assertEqual(list(table.item(table.get_children()[0], 'values')), ['ARTES', '', '9.5', '', ''])
        self.assertIn('disabled', buttons['Lançar notas do boletim'].state())
        check.invoke()
        self.assertNotIn('disabled', buttons['Lançar notas do boletim'].state())
        table.selection_set(table.get_children()[0])
        period = next(w for w in widgets if isinstance(w, self.ttk.Combobox) and tuple(w['values']) == ('1', '2', '3', '4'))
        period.set('2')
        period.event_generate('<<ComboboxSelected>>')
        self.root.update()
        entry = next(w for w in widgets if isinstance(w, self.ttk.Entry) and not isinstance(w, self.ttk.Combobox) and int(w.cget('width')) == 8)
        entry.delete(0, 'end')
        entry.insert(0, '8,0')
        buttons['Aplicar correção'].invoke()
        buttons['Reprocessar JSON existente'].invoke()
        self.assertIn('disabled', buttons['Lançar notas do boletim'].state())
        self.assertEqual(list(table.item(table.get_children()[0], 'values')), ['ARTES', '', '8.0', '', ''])
        check.invoke()
        buttons['Salvar revisão'].invoke()
        saved = b.carregar(self.folder.name, '202600001')['boletins'][str(datetime.now().year)]
        self.assertEqual(saved['notas'], [nota('2', '8.0')])
        self.assertEqual(b.linhas_conferencia(saved['notas']), [list(table.item(table.get_children()[0], 'values'))])
        self.env['messagebox'].showerror.assert_not_called()
        self.env['garantir_sessao_gemul'].assert_not_called()

    def test_window_checkbox_never_enables_launch_or_mean_for_unresolved_data(self):
        self.env['estado_boletim']['resultado'] = documento([nota('1 ou 2')])
        widgets, table, buttons, check = self.open()
        check.invoke()
        for name in ('Lançar notas do boletim', 'Abrir disciplina no GEMUL', 'Complementar notas pela média'):
            self.assertIn('disabled', buttons[name].state())
        buttons['Lançar notas do boletim'].invoke()
        self.env['garantir_sessao_gemul'].assert_not_called()


class JsonPayloadBrowserTests(unittest.TestCase):
    setUpClass = classmethod(browser_fixture.GradeSubmissionTests.setUpClass.__func__)
    tearDownClass = classmethod(browser_fixture.GradeSubmissionTests.tearDownClass.__func__)
    setUp = browser_fixture.GradeSubmissionTests.setUp
    tearDown = browser_fixture.GradeSubmissionTests.tearDown
    serve = browser_fixture.GradeSubmissionTests.serve

    def test_recovered_json_matches_table_cache_and_actual_mocked_post(self):
        review = RevisaoBoletim(documento([nota()]))
        payload = review.para_lancamento(review.linhas(), True)
        with tempfile.TemporaryDirectory() as folder:
            b.salvar(folder, '202600001', payload, ['synthetic.pdf'])
            cached = b.carregar(folder, '202600001')['boletins'][self.year]
            result = b.lancar(self.page, 'https://gemul.test', cached, self.turma, timeout_ms=4000)
        self.assertEqual(result['notas'], 1)
        self.assertEqual(self.writes[0]['txtNota_1_00'], '')
        self.assertEqual(self.writes[0]['txtNota_1_01'], '9,5')
        self.assertEqual(self.saved['695']['02'], '7')  # Existing third term preserved.
        self.assertEqual(b.linhas_conferencia(cached['notas']), review.linhas())


if __name__ == '__main__':
    unittest.main()
