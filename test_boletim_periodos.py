from copy import deepcopy
from pathlib import Path
import ast
import tempfile
import unittest
from unittest.mock import Mock

import boletim_bimestral as b


class PeriodTests(unittest.TestCase):
    def data(self, cells):
        return dict(numero_matricula='202600001', nome_aluno='TESTE SINTETICO', ano='2026', turma='A',
                    notas=[dict(disciplina='ARTES', bimestre=str(term), nota=grade,
                                cabecalho_bimestre=header) for term, grade, header in cells])

    def test_required_example_survives_review_and_persistence(self):
        data = self.data([(1, '', '1º'), (2, '8,0', '2º'), (3, '7,0', '3º'), (4, '', '4º')])
        data = b.conferir_periodos_extraidos(data)
        with tempfile.TemporaryDirectory() as folder:
            result = b.salvar(folder, '202600001', data, ['synthetic.pdf'])
            self.assertEqual(b.linhas_conferencia(result['notas']), [['ARTES', '', '8.0', '7.0', '']])
            restored = b.carregar(folder, '202600001')['boletins']['2026']
            self.assertEqual(restored['extracao_original']['notas'][1]['nota'], '8,0')
            self.assertEqual(b.notas_da_conferencia(b.linhas_conferencia(restored['notas'])), result['notas'])

    def test_single_later_terms_nonsequential_and_zero(self):
        for term in (2, 3, 4):
            data = b.conferir_periodos_extraidos(self.data([(term, 0, f'{term}º bimestre')]))
            self.assertEqual(b.validar(data, '202600001')['notas'][0]['nota'], '0')
            self.assertEqual(b.validar(data, '202600001')['notas'][0]['bimestre'], str(term))
        data = b.conferir_periodos_extraidos(self.data([(4, '6', '4º'), (2, '8', '2º')]))
        self.assertEqual(b.linhas_conferencia(b.validar(data, '202600001')['notas']), [['ARTES', '', '8', '', '6']])

    def test_ambiguous_shifted_recovery_and_total_are_pending(self):
        for term, header in [('1', '2º bimestre'), ('2', ''), ('2', '2º Recuperação'), ('2', 'Média 2º'), ('2', '1º e 2º')]:
            result = b.conferir_periodos_extraidos(self.data([(term, '8', header)]))
            result = b.validar(result, '202600001')
            self.assertEqual(result['notas'], [])
            self.assertEqual(len(result['pendencias_periodos']), 1)
            with self.assertRaisesRegex(ValueError, 'ambíguos'):
                b.lancar(Mock(), '', result, 'A')
            with self.assertRaises(ValueError):
                b.preparar_tela(Mock(), '', result, 'A', 'ARTES')

    def test_prompt_and_schema_require_header_evidence(self):
        item = b.SCHEMA['properties']['notas']['items']
        self.assertIn('cabecalho_bimestre', item['required'])
        tree = ast.parse(Path('main.py').read_text(encoding='utf-8-sig'))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'extrair_campos_boletim_com_openai')
        code = ast.unparse(node)
        self.assertIn('conferir_periodos_extraidos', code)
        self.assertIn('nunca da ordem', code)


if __name__ == '__main__':
    unittest.main()
